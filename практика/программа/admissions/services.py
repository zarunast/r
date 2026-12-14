from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import io
import json
import os
import re
import sqlite3
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from docx import Document
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select

from .college import display_score, is_college
from .importer import integer, normalize, text
from .models import Applicant, Application, Call, Contract, ContractEvent, Quota, SeatPlan, now


ACTIVE = ("participating", "accepted", "enrolled")
QUOTA_LABELS = {"general": "Основной конкурс", "paid": "Платное обучение",
                "special": "Особая квота", "separate": "Отдельная квота", "target": "Целевая квота"}
STAGE_LABELS = {"draft": "Черновик", "issued": "Выдан", "signed": "Подписан",
                "registered": "Зарегистрирован", "cancelled": "Отменён"}
LOCATIONS = {"admissions", "applicant", "accounting", "archive"}
TRANSITIONS = {
    "draft": {"issued", "cancelled"}, "issued": {"signed", "cancelled"},
    "signed": {"registered", "cancelled"}, "registered": {"cancelled"}, "cancelled": set(),
}


def moscow_today():
    try:
        zone = ZoneInfo("Europe/Moscow")
    except ZoneInfoNotFoundError:
        zone = timezone(timedelta(hours=3))
    return datetime.now(zone).date()


def require(session, model, key):
    obj = session.get(model, key)
    if obj is None:
        raise LookupError("Запись не найдена")
    return obj


def group_query(year, direction=None, campaign=None, study_form=None, quota=None):
    q = select(Application).where(Application.year == year)
    for name, value in {"direction": direction, "campaign": campaign, "study_form": study_form, "quota": quota}.items():
        if value is not None:
            q = q.where(getattr(Application, name) == value)
    return q


def contest_query(year, direction=None, campaign=None, study_form=None, quota=None):
    query = group_query(year, direction, campaign, study_form, quota).where(Application.status.in_(ACTIVE))
    if is_college(campaign):
        query = query.where(Application.source["Средний балл аттестата"].as_string().is_not(None))
    return query


def ranking(session, year, direction, campaign, study_form, quota):
    """Ничьи разрешаются номером для стабильности; это не правило приказа о зачислении."""
    q = contest_query(year, direction, campaign, study_form, quota)
    rows = session.scalars(q.order_by(Application.total_score.desc(), Application.applicant_number)).all()
    result = []
    previous = None
    place = 0
    for index, app in enumerate(rows, 1):
        if app.total_score != previous:
            place = index
        previous = app.total_score
        result.append({"applicant_number": app.applicant_number, "score": display_score(app),
                       "quota": app.quota, "direction": app.direction, "rank": place})
    return result


def all_rankings(session, year, direction, campaign, study_form):
    return {q.value: ranking(session, year, direction, campaign, study_form, q.value) for q in Quota}


def forecast(session, application):
    a = application
    rows = ranking(session, a.year, a.direction, a.campaign, a.study_form, a.quota)
    own = next((r for r in rows if r["applicant_number"] == a.applicant_number), None)
    seats = session.scalar(select(SeatPlan).where(
        SeatPlan.year == a.year, SeatPlan.campaign == a.campaign,
        SeatPlan.direction == a.direction, SeatPlan.study_form == a.study_form, SeatPlan.quota == a.quota))
    result = {"method": "rules_v1", "probability": None, "rank": own["rank"] if own else None,
              "seats": seats.seats if seats else None, "assessment": "unknown",
              "factors": ["Расчёт по текущему рейтингу, без обученной ИИ-модели и гарантии зачисления."]}
    if own is None:
        result["factors"].append("Заявление не участвует в действующем конкурсе.")
    elif seats is None:
        result["factors"].append("План мест не задан.")
    else:
        better = sum(r["score"] > display_score(a) for r in rows)
        tied = sum(r["score"] == display_score(a) for r in rows)
        if better >= seats.seats:
            result["assessment"] = "outside_seats"
        elif better + tied <= seats.seats:
            result["assessment"] = "within_seats"
        else:
            result["assessment"] = "tie_at_boundary"
        result["factors"].append("Не учитывает будущие заявления, отзыв согласий и правила разрешения равных баллов.")
    return result


def create_contract(session, application_id, number, actor):
    app = require(session, Application, application_id)
    if app.quota != Quota.PAID.value:
        raise ValueError("Договор доступен только для платного заявления")
    if app.status in {"withdrawn", "rejected"}:
        raise ValueError("Заявление отозвано или отклонено")
    if session.scalar(select(Contract).where((Contract.number == number) | (Contract.application_id == application_id))):
        raise ValueError("Договор с таким номером или для этого заявления уже существует")
    contract = Contract(number=number, application_id=application_id)
    session.add(contract)
    session.flush()
    session.add(ContractEvent(contract_id=contract.id, actor=actor,
                              changes={"created": True, "location": "admissions", "stage": "draft"}))
    return contract


def update_contract(session, contract, actor, *, location=None, stage=None, paid=None):
    changes = {}
    if location is not None and location not in LOCATIONS:
        raise ValueError("Неизвестное местоположение договора")
    if stage is not None and stage != contract.stage and stage not in TRANSITIONS[contract.stage]:
        raise ValueError("Недопустимый переход этапа договора")
    if paid is True and (stage or contract.stage) == "cancelled":
        raise ValueError("Нельзя подтвердить оплату отменённого договора")
    for field, value in {"location": location, "stage": stage, "paid": paid}.items():
        if value is not None and value != getattr(contract, field):
            changes[field] = {"from": getattr(contract, field), "to": value}
            setattr(contract, field, value)
    if changes:
        session.add(ContractEvent(contract_id=contract.id, actor=actor, changes=changes))
    return contract


def reconcile_payments(session, file, actor):
    """Файл подтверждённых полных оплат: номер договора + Оплачен. Отсутствие не отменяет оплату."""
    workbook = load_workbook(file, read_only=True, data_only=True)
    from .importer import boolean
    report = {"confirmed": 0, "unchanged": 0, "errors": []}
    try:
        rows = workbook.active.iter_rows(values_only=True)
        header = [normalize(v) for v in next(rows, ())]
        if "номердоговора" not in header or "оплачен" not in header:
            raise ValueError("В файле оплаты нужны столбцы «Номер договора», «Оплачен»")
        n, p = header.index("номердоговора"), header.index("оплачен")
        contracts = {c.number: c for c in session.scalars(select(Contract))}
        for line, row in enumerate(rows, 2):
            if not any(v is not None for v in row):
                continue
            try:
                contract = contracts.get(text(row[n]))
                if contract is None:
                    raise ValueError("Договор не найден")
                if not boolean(row[p]) or contract.paid:
                    report["unchanged"] += 1
                    continue
                update_contract(session, contract, actor, paid=True)
                report["confirmed"] += 1
            except ValueError as error:
                report["errors"].append({"row": line, "error": str(error)})
        return report
    finally:
        workbook.close()


def call_queue(session, year, change_deadline, payment_deadline, today=None, *, review=False):
    today = today or moscow_today()
    reasons = []
    if change_deadline and change_deadline - timedelta(days=7) <= today <= change_deadline:
        reasons.append("direction_deadline")
    if payment_deadline and payment_deadline - timedelta(days=7) <= today <= payment_deadline:
        reasons.append("payment_deadline")
    if review:
        reasons.append("review_application")
    if not reasons:
        return []
    apps = session.scalars(group_query(year, quota=Quota.PAID.value).where(Application.status.in_(("new", "pending", "participating", "accepted") if review else ACTIVE)))
    contracts = {c.application_id: c for c in session.scalars(select(Contract).join(Application).where(Application.year == year))}
    last_calls = {}
    for call in session.scalars(select(Call).join(Application).where(Application.year == year).order_by(Call.at, Call.id)):
        last_calls[call.application_id] = call
    result = []
    for app in apps:
        contract = contracts.get(app.id)
        if contract and (contract.paid or contract.stage == "cancelled"):
            continue
        last = last_calls.get(app.id)
        if last and last.result == "declined":
            continue
        person = require(session, Applicant, app.applicant_number)
        score = (40 if app.consent else 0) + (25 if app.priority == 1 else 0)
        score += 30 if contract and contract.stage in {"signed", "registered"} else 0
        result.append({"application_id": app.id, "applicant_number": app.applicant_number,
                       "phone": person.profile.get("Телефон", ""), "direction": app.direction,
                       "priority_score": score, "method": "rules_v1", "reasons": reasons,
                       "last_result": last.result if last else None})
    return sorted(result, key=lambda r: (-r["priority_score"], r["applicant_number"], r["application_id"]))


def statistics(session, year):
    groups = session.execute(select(Application.direction, Application.campaign, Application.study_form,
                                    Application.quota, func.count(Application.id)).where(Application.year == year)
                             .group_by(Application.direction, Application.campaign, Application.study_form, Application.quota)).all()
    plans = {(p.direction, p.campaign, p.study_form, p.quota): p.seats
             for p in session.scalars(select(SeatPlan).where(SeatPlan.year == year))}
    statuses = dict(session.execute(select(Application.status, func.count()).where(Application.year == year)
                                   .group_by(Application.status)).all())
    active_counts = {(d, c, f, q): count for d, c, f, q, count in session.execute(
        select(Application.direction, Application.campaign, Application.study_form, Application.quota, func.count())
        .where(Application.year == year, Application.status.in_(ACTIVE))
        .group_by(Application.direction, Application.campaign, Application.study_form, Application.quota))}
    return {"year": year, "applications": sum(statuses.values()), "statuses": statuses,
            "applicants": session.scalar(select(func.count(func.distinct(Application.applicant_number))).where(Application.year == year)),
            "groups": [{"direction": d, "campaign": c, "study_form": f, "quota": q, "applications": count,
                        "active": active_counts.get((d, c, f, q), 0), "seats": plans.get((d, c, f, q)),
                        "overcrowded": active_counts.get((d, c, f, q), 0) > plans[(d, c, f, q)]
                        if (d, c, f, q) in plans else None} for d, c, f, q, count in groups]}


def ranking_sheet_title(index, direction):
    # Excel ограничивает длину имени листа и набор допустимых символов.
    label = re.sub(r"[\[\]:*?/\\]", " ", direction).strip(" '")
    return f"{index:02d} {label}"[:31].rstrip(" '")


def xlsx_bytes(rows, *, extra_sheets=None, ranking_sheets=None):
    workbook = Workbook()
    workbook.active.title = "Отчёт"

    def safe(value):
        # Запрещаем формулы из внешнего Excel в экспортируемых строках.
        return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value

    if ranking_sheets:
        workbook.remove(workbook.active)
        targets = [(workbook.create_sheet(title), records) for title, records in ranking_sheets]
    else:
        targets = [(workbook.active, rows), *(
            (workbook.create_sheet(title), records) for title, records in (extra_sheets or {}).items()
        )]
    for ws, records in targets:
        if records or ranking_sheets:
            columns = list(records[0]) if records else ["Место", "Номер абитуриента",
                "Средний балл аттестата", "Категория", "Направление", "Форма обучения", "Уровень"]
            ws.append(columns)
            for row in records:
                ws.append([safe(row.get(k)) for k in columns])
            if "Средний балл аттестата" in columns:
                score_column = columns.index("Средний балл аттестата") + 1
                for cell in ws.iter_cols(min_col=score_column, max_col=score_column, min_row=2):
                    for value in cell:
                        value.number_format = "0.0000"
            if ws is not workbook.active and not ranking_sheets:
                ws.freeze_panes = "B2"
                for index, key in enumerate(columns, 1):
                    ws.column_dimensions[get_column_letter(index)].width = (
                        56 if index == 1 else max(14, len(key) + 2)
                    )
                for cell in ws[1] + ws[ws.max_row]:
                    cell.font = Font(bold=True)
                for row_index in range(2, ws.max_row + 1):
                    ws.cell(row_index, 1).alignment = Alignment(wrap_text=True, vertical="center")
                    ws.row_dimensions[row_index].height = 30
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def ranking_report_rows(rows, campaign):
    score_label = "Средний балл аттестата" if is_college(campaign) else "Конкурсные баллы"
    return [{"Место": row["rank"], "Номер абитуриента": row["applicant_number"],
             score_label: row["score"], "Категория": QUOTA_LABELS[row["quota"]],
             "Направление": row.get("direction", "")} for row in rows]


def pdf_bytes(rows, campaign=""):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    paths = (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
             Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf",
             Path("/System/Library/Fonts/Supplemental/Arial.ttf"))
    font = next((candidate for candidate in paths if candidate.is_file()), None)
    if font is None:
        raise ValueError("Для отчёта PDF установите DejaVu Sans или Arial")
    pdfmetrics.registerFont(TTFont("ReportSans", str(font)))
    out = io.BytesIO()
    score_label = "Средний балл аттестата" if is_college(campaign) else "Конкурсные баллы"
    data = [["Место", "Номер абитуриента", score_label, "Категория"]]
    for row in ranking_report_rows(rows, campaign):
        cells = list(row.values())[:4]
        if is_college(campaign):
            cells[2] = f"{cells[2]:.4f}".replace(".", ",")
        data.append(cells)
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), "ReportSans"),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                               ("GRID", (0, 0), (-1, -1), .3, colors.grey)]))
    SimpleDocTemplate(out, pagesize=A4).build([table])
    return out.getvalue()


def render_contract(session, contract, template, fields=None):
    """Маркеры {{name}} могут быть разбиты Word на несколько runs; оформление абзаца сохраняется частично."""
    app = require(session, Application, contract.application_id)
    person = require(session, Applicant, app.applicant_number)
    values = {"contract_number": contract.number, "applicant_number": person.number,
              "full_name": " ".join(filter(None, [person.surname, person.first_name, person.patronymic])),
              "direction": app.direction, "study_form": app.study_form, "year": str(app.year),
              "snils": person.profile.get("СНИЛС", ""), "passport_series": person.profile.get("Серия", ""),
              "passport_number": person.profile.get("Номер", ""), "date": now().date().isoformat()}
    if fields:
        values.update(fields)
    document = Document(template)
    def replace_container(container):
        for paragraph in container.paragraphs:
            original = paragraph.text
            replaced = original
            for name, value in values.items():
                replaced = replaced.replace("{{" + name + "}}", value)
            if replaced != original:
                if paragraph.runs:
                    paragraph.runs[0].text = replaced
                    for run in paragraph.runs[1:]:
                        run.text = ""
                else:
                    paragraph.add_run(replaced)
            if "{{" in replaced:
                raise ValueError("В шаблоне есть неподдерживаемый маркер")
        for table in container.tables:
            for row in table.rows:
                for cell in row.cells:
                    replace_container(cell)
    replace_container(document)
    for section in document.sections:
        replace_container(section.header)
        replace_container(section.footer)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def export_1c(session, year, format="json"):
    records = []
    contracts = {c.application_id: c for c in session.scalars(select(Contract))}
    for app, person in session.execute(select(Application, Applicant).join(Applicant)
                                      .where(Application.year == year, Application.status == "enrolled",
                                             Application.enrolled_at.is_not(None))):
        contract = contracts.get(app.id)
        records.append({"applicant_number": person.number,
                        "full_name": " ".join(filter(None, [person.surname, person.first_name, person.patronymic])),
                        "passport_series": person.profile.get("Серия", ""),
                        "passport_number": person.profile.get("Номер", ""), "snils": person.profile.get("СНИЛС", ""),
                        "direction": app.direction, "study_form": app.study_form,
                        "enrolled_at": app.enrolled_at.date().isoformat(), "contract_number": contract.number if contract else None})
    if format == "json":
        return json.dumps({"schema_version": 1, "students": records}, ensure_ascii=False).encode()
    if format != "xml":
        raise ValueError("Формат должен быть json или xml")
    root = Element("students", schema_version="1")
    for record in records:
        child = SubElement(root, "student")
        for key, value in record.items():
            SubElement(child, key).text = value or ""
    return tostring(root, encoding="utf-8", xml_declaration=True)


def backup_database(db, destination):
    path = Path(destination)
    source_path = db.engine.url.database
    if source_path == ":memory:" or path.resolve() == Path(source_path).resolve():
        raise ValueError("Нужны файловая БД и отдельный путь резервной копии")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise ValueError("Резервная копия по этому пути уже существует")
    # sqlite backup API корректно учитывает WAL и параллельные транзакции.
    connection = db.engine.raw_connection()
    try:
        with closing(sqlite3.connect(path)) as target:
            connection.driver_connection.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Проверка резервной копии не пройдена")
    finally:
        connection.close()
    path.chmod(0o600)
    return str(path)


FAQ = {
    "номер": "Номер абитуриента указан в заявлении в личном кабинете Госуслуг (ЕПГУ). Введите его полностью, включая нули в начале. ФИО, паспорт и СНИЛС для поиска на портале не нужны.",
    "епгу": "Номер абитуриента находится в заявлении на Госуслугах. Сохраните все ведущие нули при поиске. Не отправляйте паспортные данные и СНИЛС в чат.",
    "шанс": "Оценка сравнивает текущее место в рейтинге с планом мест по выбранной категории. Она не гарантирует зачисления и не является обученной ИИ-моделью. Без плана мест оценка недоступна.",
    "прогноз": "Оценка основана на текущем рейтинге и плане мест. Будущие заявления, отзыв согласий и официальное разрешение ничьих могут изменить результат. Решение о зачислении оформляется приказом.",
    "документ": "Подготовьте паспорт, документ об образовании и СНИЛС. Перечень льготных документов уточните в комиссии.",
    "договор": "Для платного обучения договор оформляет приёмная комиссия; статус и оплату уточняйте у секретаря.",
    "рейтинг": "Рейтинг доступен по номеру абитуриента, направлению, форме обучения и категории конкурса.",
    "срок": "Даты устанавливаются ежегодными правилами приёма БГТУ. Уточните актуальные сроки в комиссии.",
    "соглас": "Порядок подачи согласия уточняйте в действующих правилах приёма БГТУ и в личном кабинете Госуслуг. Открытый портал не принимает согласия и не заменяет официальное заявление.",
    "зачисл": "Зачисление подтверждается приказом университета. Место в конкурсном списке и оценка положения не являются приказом о зачислении.",
}


def chatbot(question):
    question = question.lower()
    if "договор" in question or "оплат" in question:
        return FAQ["договор"]
    if "когда" in question:
        return FAQ["срок"]
    for word, answer in FAQ.items():
        if word in question:
            return answer
    return "Уточните вопрос о документах, договоре, рейтинге или сроках. За индивидуальной консультацией обратитесь в комиссию."
