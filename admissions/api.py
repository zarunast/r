from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timezone
import io
import ipaddress
from itertools import groupby
import os
from pathlib import Path
import tempfile
from typing import Literal
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError

from .db import Database
from .exam_policy import selected_scores, subject_groups
from .importer import backfill_missing_scores, import_epgu
from .models import Applicant, Application, Call, Contract, ContractEvent, Quota, SeatPlan, User, now
from .security import ROLES, authenticate, decode_token, register_staff, token_for, add_user
from . import services as svc


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StaffRegistration(Input):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=10, max_length=72)
    role: Literal["operator", "editor", "examiner"]
    invitation: str | None = Field(default=None, min_length=1, max_length=128)


class ApplicantData(Input):
    number: str = Field(pattern=r"^[0-9A-Za-z_-]{1,64}$")
    surname: str = Field(default="", max_length=200)
    first_name: str = Field(default="", max_length=200)
    patronymic: str = Field(default="", max_length=200)
    profile: dict = Field(default_factory=dict)


class ApplicantPatch(Input):
    surname: str | None = Field(default=None, max_length=200)
    first_name: str | None = Field(default=None, max_length=200)
    patronymic: str | None = Field(default=None, max_length=200)
    profile: dict | None = None


class Group(Input):
    year: int = Field(ge=2000, le=2100)
    direction: str = Field(min_length=1, max_length=300)
    campaign: str = Field(min_length=1, max_length=100)
    study_form: str = Field(min_length=1, max_length=100)
    quota: Quota = Quota.GENERAL


class ApplicationData(Group):
    applicant_number: str
    priority: int = Field(default=1, ge=1, le=100)
    exam_scores: dict[str, int] = Field(default_factory=dict)
    achievements: int = Field(default=0, ge=0, le=100)
    consent: bool = False


class ApplicationPatch(Input):
    status: Literal["participating", "pending", "accepted", "withdrawn", "rejected"] | None = None
    priority: int | None = Field(default=None, ge=1, le=100)
    consent: bool | None = None
    exam_scores: dict[str, int] | None = None
    achievements: int | None = Field(default=None, ge=0, le=100)


class ExamResult(Input):
    exam_scores: dict[str, StrictInt] = Field(min_length=1, max_length=20)
    previous_scores: dict[str, int]
    previous_total: int


class RegistrationData(Input):
    applicant: ApplicantData
    application: ApplicationData


class PlanData(Group):
    seats: int = Field(ge=0, le=100000)


class ContractData(Input):
    application_id: int
    number: str = Field(min_length=1, max_length=100)


class ContractBatch(Input):
    year: int = Field(ge=2000, le=2100)
    application_ids: list[int] = Field(min_length=1, max_length=50)


class ContractPatch(Input):
    location: Literal["admissions", "applicant", "accounting", "archive"] | None = None
    stage: Literal["draft", "issued", "signed", "registered", "cancelled"] | None = None
    paid: bool | None = None


class CallData(Input):
    application_id: int
    result: Literal["no_answer", "interested", "callback", "declined", "confirmed"]
    comment: str = Field(default="", max_length=2000)


class EnrollmentData(Input):
    order_number: str = Field(min_length=1, max_length=100)
    enrolled_at: date


class ConsolidatedOrder(EnrollmentData):
    year: int = Field(ge=2000, le=2100)
    order_date: date
    protocol_number: str = Field(min_length=1, max_length=100)
    protocol_date: date


class OrderDraft(Group):
    application_ids: list[int] = Field(min_length=1, max_length=2000)
    order_number: str = Field(min_length=1, max_length=100)
    order_date: date
    enrolled_at: date
    protocol_number: str = Field(default="", max_length=100)
    protocol_date: date | None = None


def model_dict(obj):
    result = {c.name: getattr(obj, c.name) for c in obj.__table__.columns}
    # SQLite хранит UTC без суффикса timezone; в JSON возвращаем явный UTC.
    return {k: v.replace(tzinfo=timezone.utc) if isinstance(v, datetime) and v.tzinfo is None else v
            for k, v in result.items()}


def score_values(exams, achievements):
    if not exams or any(type(v) is not int or not 0 <= v <= 100 for v in exams.values()):
        raise ValueError("Укажите выбранные для конкурса экзамены с баллами от 0 до 100")
    return sum(exams.values()) + achievements


@contextmanager
def upload_path(file, suffix, limit=25 * 1024 * 1024):
    with tempfile.TemporaryDirectory(prefix="admissions-") as folder:
        path = Path(folder) / ("upload" + suffix)
        size = 0
        with path.open("wb") as stream:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "Файл больше 25 МБ")
                stream.write(chunk)
        try:
            with ZipFile(path) as archive:
                if sum(i.file_size for i in archive.infolist()) > 200 * 1024 * 1024:
                    raise HTTPException(413, "Слишком большой распакованный документ")
        except BadZipFile:
            raise ValueError("Ожидается корректный XLSX/DOCX файл") from None
        yield path


def create_app(database_url=None, jwt_secret=None, internal_networks=None, *, local_registration=False):
    secret = jwt_secret or os.environ.get("JWT_SECRET", "")
    if len(secret.encode()) < 32:
        raise RuntimeError("Задайте JWT_SECRET длиной не менее 32 байт")
    db = Database(database_url or os.environ.get("DATABASE_URL", "sqlite:///data/admissions.sqlite3"))
    presentation_date = os.environ.get("ADMISSIONS_PRESENTATION_DATE")
    as_of = date.fromisoformat(presentation_date) if presentation_date else None
    networks = [ipaddress.ip_network(s.strip()) for s in
                (internal_networks or os.environ.get("INTERNAL_NETWORKS", "127.0.0.0/8,::1/128")).split(",")]

    @asynccontextmanager
    async def lifespan(app):
        db.create_schema()
        from .seat_reference import seed_seat_plans
        with db.uow() as connection:
            backfill_missing_scores(connection)
            seed_seat_plans(connection, 2026)
        yield
        db.engine.dispose()

    app = FastAPI(title="АИС приёмной комиссии БГТУ", version="0.3.0", lifespan=lifespan)
    app.state.db = db
    oauth = OAuth2PasswordBearer(tokenUrl="/auth/token")

    @app.exception_handler(ValueError)
    async def bad_value(request, exc):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(LookupError)
    async def missing(request, exc):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": "Конфликт уникальности или связанных записей"})

    @app.middleware("http")
    async def security_headers(request, call_next):
        if request.url.path in {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}:
            try:
                local_only(request)
            except HTTPException as error:
                return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def session(request: Request):
        with db.uow() as s:
            yield s
            from .web import record_activity
            record_activity(s, request)

    def local_only(request: Request):
        try:
            address = ipaddress.ip_address(request.client.host)
        except (ValueError, AttributeError):
            raise HTTPException(403, "Доступ только из сети приёмной комиссии") from None
        if not any(address in n for n in networks):
            raise HTTPException(403, "Доступ только из сети приёмной комиссии")

    def signed_in(request: Request, token=Depends(oauth), s=Depends(session), _=Depends(local_only)):
        try:
            user_id = decode_token(token, secret)
        except ValueError:
            raise HTTPException(401, "Недействительный токен", headers={"WWW-Authenticate": "Bearer"}) from None
        user = s.get(User, user_id)
        if not user or not user.active:
            raise HTTPException(401, "Пользователь недоступен")
        request.state.actor = user.login
        return user

    def access(*roles):
        def require_role(user=Depends(signed_in)):
            if user.role not in roles:
                raise HTTPException(403, "Недостаточно прав для этой операции")
            return user
        return require_role

    staff = access("operator")
    private = [Depends(staff)]

    @app.get("/auth/me")
    def me(user=Depends(signed_in)):
        return {"id": user.id, "login": user.login, "display_name": user.login,
                "role": ROLES[user.role], "role_id": user.role}

    examiner = [Depends(access("examiner"))]

    @app.get("/exam-review/gradebook", dependencies=examiner)
    def exam_gradebook(year: int = Query(ge=2000, le=2100), q: str = Query("", max_length=200),
                       page: int = Query(0, ge=0, le=10000), s=Depends(session)):
        name = func.trim(Applicant.surname + " " + Applicant.first_name + " " + Applicant.patronymic)
        filters = [Application.year == year, Application.status.not_in(svc.CLOSED), svc.current_application()]
        for term in q.lower().replace("ё", "е").split():
            filters.append(or_(func.replace(func.lower(name), "ё", "е").contains(term, autoescape=True),
                               Applicant.number == term))
        query = select(Application, Applicant).join(Applicant).where(*filters)
        rows = s.execute(query.order_by(Applicant.surname, Applicant.first_name, Applicant.patronymic,
                                        Applicant.number, Application.id).limit(26).offset(page * 25)).all()
        return {"has_more": len(rows) > 25, "rows": [{
            "id": app.id, "number": person.number,
            "name": " ".join(filter(None, [person.surname, person.first_name, person.patronymic])),
            "direction": app.direction, "study_form": app.study_form, "quota": app.quota,
            "exams": app.exams, "total_score": app.total_score, "achievements": app.achievements,
            "enrolled_at": app.enrolled_at, "locked": app.status in svc.FINAL_ENROLLMENT, "subjects": subject_groups(app.direction, app.source),
        } for app, person in rows[:25]]}

    @app.get("/exam-review/applicants", dependencies=examiner)
    def exam_applicants(q: str = Query(min_length=2, max_length=200), s=Depends(session)):
        name = func.trim(Applicant.surname + " " + Applicant.first_name + " " + Applicant.patronymic)
        terms = q.lower().replace("ё", "е").split()
        if not terms:
            return []
        matches = select(Applicant).where(*(func.replace(func.lower(name), "ё", "е").contains(
            term, autoescape=True) for term in terms))
        return [{"number": p.number, "name": " ".join(filter(None, [p.surname, p.first_name, p.patronymic]))}
                for p in s.scalars(matches.order_by(Applicant.surname, Applicant.first_name, Applicant.number).limit(50))]

    @app.get("/exam-review/applicants/{number}", dependencies=examiner)
    def exam_applicant(number: str, s=Depends(session)):
        person = svc.require(s, Applicant, number)
        applications = s.scalars(select(Application).where(Application.applicant_number == number)
                                 .order_by(Application.year.desc(), Application.id))
        return {
            "number": person.number,
            "name": " ".join(filter(None, [person.surname, person.first_name, person.patronymic])),
            "applications": [{key: value for key, value in model_dict(item).items() if key in {
                "id", "year", "campaign", "direction", "study_form", "quota",
                "exams", "total_score", "achievements", "enrolled_at",
            }} for item in applications],
        }

    @app.put("/exam-review/applications/{application_id}/scores", dependencies=examiner)
    def save_exam_result(application_id: int, body: ExamResult, s=Depends(session)):
        item = svc.require(s, Application, application_id)
        if item.source.get("_missing_from_snapshot"):
            raise HTTPException(409, "Заявление отсутствует в актуальной выгрузке")
        if item.status in svc.FINAL_ENROLLMENT or item.enrolled_at:
            raise HTTPException(409, "Заявление уже зачислено")
        exams = {name.strip(): score for name, score in body.exam_scores.items()}
        if len(exams) != len(body.exam_scores) or any(not name or len(name) > 120 for name in exams):
            raise ValueError("Укажите разные названия экзаменов длиной до 120 символов")
        score_values(exams, 0)
        recorded = {**item.exams, **exams}
        groups = subject_groups(item.direction, item.source)
        total = score_values(selected_scores(recorded, groups) if groups else exams, item.achievements)
        if item.exams != body.previous_scores or item.total_score != body.previous_total:
            raise HTTPException(409, "Баллы уже изменены. Откройте карточку повторно.")
        result = s.execute(update(Application).where(
            Application.id == item.id, Application.exams == item.exams,
            Application.total_score == item.total_score, Application.achievements == item.achievements,
            Application.status == item.status, Application.source == item.source,
            Application.enrolled_at.is_(None),
        ).values(exams=recorded, total_score=total,
                 source={key: value for key, value in item.source.items() if key != "_score_calculated"}))
        if result.rowcount != 1:
            raise HTTPException(409, "Заявление уже изменено. Откройте карточку повторно.")
        return {"exams": recorded, "total_score": total}
    @app.get("/health")
    def health(s=Depends(session)):
        s.execute(select(1))
        return {"status": "ok"}

    def login_as(role, form, s):
        user = authenticate(s, form.username, form.password)
        if user is None or (role is not None and user.role != role):
            raise HTTPException(401, "Неверный логин или пароль для этого входа")
        return {"access_token": token_for(user, secret), "token_type": "bearer"}

    def register_without_code(request: Request):
        return local_registration and ipaddress.ip_address(request.client.host).is_loopback

    @app.get("/auth/registration", dependencies=[Depends(local_only)])
    def registration_options(request: Request):
        return {"requires_invitation": not register_without_code(request)}

    @app.post("/auth/register", dependencies=[Depends(local_only)], status_code=201)
    def register_account(body: StaffRegistration, request: Request, s=Depends(session)):
        if body.invitation is None and register_without_code(request):
            add_user(s, body.username, body.password, body.role)
        elif body.invitation is not None:
            register_staff(s, body.username, body.password, body.role, body.invitation)
        else:
            raise ValueError("Введите код приглашения")
        return {"created": True}

    @app.post("/auth/token", dependencies=[Depends(local_only)])
    def login(form: OAuth2PasswordRequestForm = Depends(), s=Depends(session)):
        return login_as(None, form, s)

    @app.post("/auth/token/{role}", dependencies=[Depends(local_only)])
    def role_login(role: Literal["editor", "examiner"],
                   form: OAuth2PasswordRequestForm = Depends(), s=Depends(session)):
        return login_as(role, form, s)

    @app.post("/imports/epgu", dependencies=private)
    def epgu(year: int = Query(ge=2000, le=2100), sheet: str | None = None, file: UploadFile = File()):
        with upload_path(file, ".xlsx") as path:
            return import_epgu(db, path, year, sheet, filename=file.filename).as_dict()

    @app.get("/applicants", dependencies=private)
    def applicants(q: str = "", year: int | None = None, contract_number: str | None = None,
                   limit: int = Query(50, ge=1, le=1000), offset: int = Query(0, ge=0), s=Depends(session)):
        stmt = select(Applicant)
        if q:
            stmt = stmt.where(or_(Applicant.number == q, Applicant.surname.icontains(q, autoescape=True),
                                  Applicant.first_name.icontains(q, autoescape=True), Applicant.patronymic.icontains(q, autoescape=True)))
        if year is not None or contract_number is not None:
            sub = select(Application.applicant_number)
            if year is not None:
                sub = sub.where(Application.year == year)
            if contract_number is not None:
                sub = sub.join(Contract).where(Contract.number == contract_number)
            stmt = stmt.where(Applicant.number.in_(sub))
        return [model_dict(a) for a in s.scalars(stmt.order_by(Applicant.number).limit(limit).offset(offset))]

    @app.post("/applicants", dependencies=private, status_code=201)
    def add_applicant(body: ApplicantData, s=Depends(session)):
        person = Applicant(**body.model_dump())
        s.add(person)
        s.flush()
        return model_dict(person)

    @app.get("/applicants/{number}", dependencies=private)
    def applicant(number: str, s=Depends(session)):
        person = svc.require(s, Applicant, number)
        application_scope = Application.applicant_number == number
        apps = s.scalars(select(Application).where(application_scope).order_by(
            Application.year.desc(), Application.priority, Application.id)).all()
        contracts = s.scalars(select(Contract).join(Application).where(application_scope)
                              .order_by(Contract.created_at.desc(), Contract.id.desc())).all()
        calls = s.scalars(select(Call).join(Application).where(application_scope)
                          .order_by(Call.at.desc(), Call.id.desc()))
        return {**model_dict(person), "applications": [model_dict(a) for a in apps],
                "contracts": [model_dict(c) for c in contracts],
                "calls": [model_dict(c) for c in calls]}

    @app.patch("/applicants/{number}", dependencies=private)
    def edit_applicant(number: str, body: ApplicantPatch, s=Depends(session)):
        person = svc.require(s, Applicant, number)
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(person, k, {**person.profile, **v} if k == "profile" else v)
        person.updated_at = now()
        return model_dict(person)

    @app.post("/applications", dependencies=private, status_code=201)
    def add_application(body: ApplicationData, s=Depends(session)):
        svc.require(s, Applicant, body.applicant_number)
        values = body.model_dump(exclude={"exam_scores"})
        values["quota"] = body.quota.value
        exams = body.exam_scores
        score_values(exams, 0)
        groups = subject_groups(body.direction)
        app_obj = Application(**values, exams=exams,
                              total_score=score_values(selected_scores(exams, groups) if groups else exams, body.achievements))
        s.add(app_obj)
        s.flush()
        return model_dict(app_obj)

    @app.post("/registry", dependencies=private, status_code=201)
    def register(body: RegistrationData, s=Depends(session)):
        if body.applicant.number != body.application.applicant_number:
            raise ValueError("Номера абитуриента и заявления должны совпадать")
        exams = body.application.exam_scores
        score_values(exams, 0)
        groups = subject_groups(body.application.direction)
        total = score_values(selected_scores(exams, groups) if groups else exams, body.application.achievements)
        person = Applicant(**body.applicant.model_dump())
        s.add(person)
        s.flush()
        values = body.application.model_dump(exclude={"exam_scores"})
        values["quota"] = body.application.quota.value
        obj = Application(**values, exams=body.application.exam_scores, total_score=total)
        s.add(obj)
        s.flush()
        return {"applicant_number": person.number, "application_id": obj.id}

    @app.patch("/applications/{application_id}", dependencies=private)
    def edit_application(application_id: int, body: ApplicationPatch, s=Depends(session)):
        obj = svc.require(s, Application, application_id)
        values = body.model_dump(exclude_none=True)
        if (obj.status in svc.FINAL_ENROLLMENT or obj.enrolled_at) and values:
            raise ValueError("Зачисленное заявление нельзя менять без отмены приказа в отдельной процедуре")
        if "achievements" in values and "exam_scores" not in values:
            raise ValueError("Для пересчёта ИД передайте выбранные exam_scores: в Excel есть альтернативные экзамены")
        if "exam_scores" in values:
            exams = values.pop("exam_scores")
            score_values(exams, 0)
            groups = subject_groups(obj.direction, obj.source)
            obj.total_score = score_values(selected_scores(exams, groups) if groups else exams,
                                           values.get("achievements", obj.achievements))
            obj.exams = exams
            obj.source = {key: value for key, value in obj.source.items() if key != "_score_calculated"}
        for k, v in values.items():
            setattr(obj, k, v)
        return model_dict(obj)

    @app.put("/seat-plans", dependencies=private)
    def plan(body: PlanData, s=Depends(session)):
        values = body.model_dump()
        values["quota"] = body.quota.value
        conditions = [getattr(SeatPlan, k) == v for k, v in values.items() if k != "seats"]
        obj = s.scalar(select(SeatPlan).where(*conditions))
        if obj:
            obj.seats = body.seats
        else:
            obj = SeatPlan(**values)
            s.add(obj)
        s.flush()
        return model_dict(obj)

    @app.get("/public/rankings")
    def public_rankings(year: int, direction: str, campaign: str, study_form: str, s=Depends(session)):
        return svc.all_rankings(s, year, direction, campaign, study_form, public_flags=True)

    @app.get("/public/applicants/{number}")
    def public_applicant(number: str, year: int, s=Depends(session)):
        rows = s.scalars(svc.group_query(year).where(Application.applicant_number == number)).all()
        if not rows:
            raise LookupError("Заявления не найдены")
        return [{"applicant_number": a.applicant_number, "score": a.total_score, "quota": a.quota,
                 "direction": a.direction, "campaign": a.campaign, "study_form": a.study_form,
                 "forecast": svc.forecast(s, a)} for a in rows]

    @app.get("/public/faq")
    def faq(question: str = Query(min_length=1, max_length=1000)):
        return {"answer": svc.chatbot(question)}

    @app.post("/contracts", dependencies=private, status_code=201)
    def new_contract(body: ContractData, user=Depends(staff), s=Depends(session)):
        return model_dict(svc.create_contract(s, body.application_id, body.number, user.login))

    @app.post("/contracts/batch", dependencies=private, status_code=201)
    def new_contracts(body: ContractBatch, user=Depends(staff), s=Depends(session)):
        from .contract_fields import draft_document

        contracts = svc.create_numbered_contracts(s, body.year, body.application_ids, user.login)
        result = io.BytesIO()
        with ZipFile(result, "w", compression=ZIP_DEFLATED) as archive:
            for contract in contracts:
                archive.writestr(f"{contract.number}.docx", draft_document(s, contract))
        return Response(result.getvalue(), status_code=201, media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="contracts.zip"'})

    @app.get("/contracts/{contract_id}/document", dependencies=private)
    def automatic_contract_document(contract_id: int, s=Depends(session)):
        from .contract_fields import draft_document

        content = draft_document(s, svc.require(s, Contract, contract_id))
        return Response(content, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": 'attachment; filename="contract.docx"'})

    @app.patch("/contracts/{contract_id}", dependencies=private)
    def contract_status(contract_id: int, body: ContractPatch, user=Depends(staff), s=Depends(session)):
        return model_dict(svc.update_contract(s, svc.require(s, Contract, contract_id), user.login,
                                              **body.model_dump(exclude_none=True)))

    @app.get("/contracts/{contract_id}/history", dependencies=private)
    def history(contract_id: int, s=Depends(session)):
        svc.require(s, Contract, contract_id)
        return [model_dict(e) for e in s.scalars(select(ContractEvent).where(ContractEvent.contract_id == contract_id)
                                                .order_by(ContractEvent.at, ContractEvent.id))]

    @app.post("/contracts/{contract_id}/document", dependencies=private)
    def contract_document(contract_id: int, template: UploadFile = File(), s=Depends(session)):
        contract = svc.require(s, Contract, contract_id)
        with upload_path(template, ".docx") as path:
            content = svc.render_contract(s, contract, path)
        return Response(content, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": 'attachment; filename="contract.docx"'})

    @app.get("/contracts/{contract_id}/document-fields", dependencies=private)
    def contract_fields(contract_id: int, s=Depends(session)):
        from .contract_fields import FIELDS, defaults
        contract = svc.require(s, Contract, contract_id)
        values = defaults(s, contract)
        return [{"key": key, "label": label, "value": values.get(key) or ""} for key, label in FIELDS.items()]

    @app.post("/contracts/{contract_id}/complete-document", dependencies=private)
    def complete_document(contract_id: int, fields: dict[str, str], s=Depends(session)):
        from .contract_fields import FIELDS, TEMPLATE
        contract = svc.require(s, Contract, contract_id)
        if fields.keys() - FIELDS.keys():
            raise ValueError("Передано неизвестное поле договора")
        missing = [label for key, label in FIELDS.items() if not fields.get(key, "").strip()]
        if missing:
            raise ValueError("Заполните поля: " + ", ".join(missing))
        values = {key: value.strip() for key, value in fields.items()}
        if any(len(value) > 240 or "{{" in value or "\n" in value or "\r" in value for value in values.values()):
            raise ValueError("Поля договора должны содержать одну строку до 240 символов")
        content = svc.render_contract(s, contract, TEMPLATE, values)
        return Response(content, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": 'attachment; filename="contract.docx"'})

    @app.post("/imports/payments", dependencies=private)
    def payments(file: UploadFile = File(), user=Depends(staff), s=Depends(session)):
        with upload_path(file, ".xlsx") as path:
            return svc.reconcile_payments(s, path, user.login)

    @app.get("/calls/queue", dependencies=private)
    def calls(year: int, change_deadline: date | None = None, payment_deadline: date | None = None,
              review: bool = False, summary: bool = False, preview: int = Query(0, ge=0, le=50), s=Depends(session)):
        queue = svc.call_queue(s, year, change_deadline, payment_deadline, today=as_of, review=review)

        if not summary:
            return queue
        high = sum(row["priority_score"] >= 65 for row in queue)
        medium = sum(40 <= row["priority_score"] < 65 for row in queue)
        counts = {"high": high, "medium": medium, "normal": len(queue) - high - medium}
        if preview:
            people = {}
            for row in queue:
                if row["phone"]:
                    people.setdefault(row["applicant_number"], row)
            return {**counts, "contacts": list(people.values())[:preview], "contact_count": len(people)}
        return counts

    @app.post("/calls", dependencies=private, status_code=201)
    def log_call(body: CallData, user=Depends(staff), s=Depends(session)):
        svc.require(s, Application, body.application_id)
        obj = Call(**body.model_dump(), actor=user.login)
        s.add(obj)
        s.flush()
        return model_dict(obj)

    @app.post("/applications/{application_id}/enroll", dependencies=private)
    def enroll(application_id: int, body: EnrollmentData, s=Depends(session)):
        obj = svc.require(s, Application, application_id)
        if obj.status not in svc.ELIGIBLE or obj.enrolled_at or obj.source.get("_missing_from_snapshot"):
            raise ValueError("Заявление не участвует в конкурсе или уже зачислено")
        other = s.scalar(select(Application).where(Application.applicant_number == obj.applicant_number,
                         Application.year == obj.year, Application.campaign == obj.campaign, Application.status.in_(svc.FINAL_ENROLLMENT)))
        if other:
            raise ValueError("Абитуриент уже зачислен в этой кампании")
        if obj.quota == Quota.PAID.value:
            contract = s.scalar(select(Contract).where(Contract.application_id == obj.id))
            if not contract or not contract.paid or contract.stage != "registered":
                raise ValueError("Для платного зачисления нужен зарегистрированный оплаченный договор")
        elif not obj.consent:
            raise ValueError("Для бюджетного зачисления требуется согласие")
        obj.status = "enrolled"
        obj.enrolled_at = datetime.combine(body.enrolled_at, datetime.min.time(), timezone.utc)
        obj.source = {**obj.source, "enrollment_order": body.order_number}
        return model_dict(obj)

    @app.get("/reports/statistics", dependencies=private)
    def stats(year: int, s=Depends(session)):
        return svc.statistics(s, year)

    @app.get("/reports/seat-reference", dependencies=private)
    def full_seat_reference():
        from .seat_reference import reference
        return reference()

    @app.get("/reports/bachelor-seat-reference", dependencies=private)
    def bachelor_seat_reference():
        from .admission_content import DATA
        return FileResponse(DATA / "bachelor-seats.json", media_type="application/json")

    @app.get("/reports/ranking-workbook", dependencies=private)
    def ranking_workbook(year: int, s=Depends(session)):
        headings = ["Направление", "Кампания", "Форма обучения",
                    "Место", "Номер ЕПГУ", "ФИО", "Баллы", "Приоритет", "Согласие", "Категория"]
        by_direction = {direction: [] for direction in s.scalars(
            select(Application.direction).where(Application.year == year).distinct().order_by(Application.direction)
        )}
        group_columns = (Application.direction, Application.campaign, Application.study_form, Application.quota)
        rows = s.execute(select(
            *group_columns, Application.applicant_number, Application.total_score,
            Application.priority, Application.consent, Applicant.surname, Applicant.first_name, Applicant.patronymic,
        ).join(Applicant).where(
            Application.year == year, Application.status.in_(svc.ACTIVE), svc.current_application(),
        ).order_by(*group_columns, *svc.competition_order()))
        for group, members in groupby(rows, key=lambda row: tuple(row[:4])):
            direction, campaign, study_form, quota = group
            previous = None
            place = 0
            for index, row in enumerate(members, 1):
                _, _, _, _, number, score, priority, consent, surname, first_name, patronymic = row
                tie = (priority == 1 and consent, score)
                if tie != previous:
                    place = index
                    previous = tie
                name = " ".join(filter(None, (surname, first_name, patronymic)))
                by_direction[direction].append(dict(zip(headings, (
                    direction, campaign, study_form, place, number, name, score, priority, "Да" if consent else "Нет", svc.QUOTA_TITLES[quota],
                ))))
        sheets = [(svc.ranking_sheet_title(index, direction), rows)
                  for index, (direction, rows) in enumerate(by_direction.items(), 1)] or [("Конкурсные списки", [])]
        return Response(svc.xlsx_bytes(sheets=sheets, columns=headings),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="ranking.xlsx"'})

    @app.post("/reports/enrollment-order", dependencies=private)
    def enrollment_order(body: ConsolidatedOrder, s=Depends(session)):
        from .enrollment_report import consolidated_document

        rows = s.execute(select(Application, Applicant).join(Applicant).where(
            Application.year == body.year,
            or_(Application.status == "enrolled", (Application.status == "in_enrollment_order") & svc.current_application()),
        ).order_by(Application.campaign, Application.study_form, Application.quota,
                   Application.direction, Application.total_score.desc(), Application.applicant_number)).all()
        if not rows:
            raise HTTPException(404, "За выбранный год нет заявлений, включённых в приказ")
        return Response(consolidated_document(rows, body),
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": 'attachment; filename="enrollment-order.docx"'})

    @app.post("/reports/enrollment-draft", dependencies=private)
    def enrollment_draft(body: OrderDraft, s=Depends(session)):
        result = svc.enrollment_draft(s, body, body.application_ids, body.order_number,
                                      body.order_date, body.enrolled_at)
        return Response(result, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": 'attachment; filename="enrollment-draft.docx"'})

    @app.get("/reports/ranking", dependencies=private)
    def report(year: int, direction: str, campaign: str, study_form: str, quota: Quota,
               format: Literal["xlsx", "pdf"] = "xlsx", s=Depends(session)):
        rows = svc.ranking(s, year, direction, campaign, study_form, quota.value)
        content = svc.xlsx_bytes(rows) if format == "xlsx" else svc.pdf_bytes(rows)
        return Response(content, media_type="application/pdf" if format == "pdf" else
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="ranking.{format}"'})

    @app.get("/reports/accounting", dependencies=private)
    def accounting(year: int, s=Depends(session)):
        rows = [{"contract_number": c.number, "applicant_number": a.applicant_number,
                 "direction": a.direction, "stage": c.stage, "paid": c.paid}
                for c, a in s.execute(select(Contract, Application).join(Application).where(Application.year == year))]
        return Response(svc.xlsx_bytes(rows), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.get("/exports/1c", dependencies=private)
    def one_c(year: int, format: Literal["json", "xml"] = "json", s=Depends(session)):
        return Response(svc.export_1c(s, year, format), media_type="application/json" if format == "json" else "application/xml")

    from .web import attach_web
    attach_web(app, db, session, staff, local_only, as_of=as_of)
    from .portal import attach_portal
    attach_portal(app, session)
    from .admission_content import attach_admission_content
    attach_admission_content(app, session, access("operator", "editor"))
    from .assistant import attach_assistant
    attach_assistant(app, session)
    return app
