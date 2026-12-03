"""Вымышленные данные для автономного учебного стенда."""
from datetime import datetime, timezone

from sqlalchemy import select

from .db import Database
from .models import ActivityEvent, Applicant, Application, Call, Contract, SeatPlan, User
from .security import add_user
from .services import create_contract, moscow_today, update_contract


URL = "sqlite:///data/practice-demo.sqlite3"
LOGIN = "practice-secretary"
PASSWORD = "Practice-2026!BGTU"
DIRECTIONS = (
    "09.02.07 Информационные системы и программирование",
    "15.02.16 Технология машиностроения",
)
CURRENT_DIRECTIONS = (
    "09.02.11 Разработка и управление программным обеспечением",
    "15.02.14 Оснащение средствами автоматизации технологических процессов и производств (по отраслям)",
    DIRECTIONS[1],
    "15.02.17 Монтаж, техническое обслуживание, эксплуатация и ремонт промышленного оборудования (по отраслям)",
    "38.02.01 Экономика и бухгалтерский учёт (по отраслям)",
)
SURNAMES = ("Волков", "Соколов", "Лебедев", "Орлов", "Фёдоров", "Козлов", "Попов", "Новиков")
MEN = ("Илья", "Егор", "Павел", "Артём", "Иван", "Алексей")
WOMEN = ("Анна", "Дарья", "Ольга", "Мария", "Софья", "Елена")
CALL_RESULTS = (
    ("no_answer", "Планируется повторный звонок"),
    ("callback", "Просьба связаться после занятий"),
    ("interested", "Запросил информацию о сроках оплаты"),
    ("confirmed", "Подтвердил получение информации"),
)



def seed(url=None):
    db = Database(url or URL)
    db.create_schema()
    try:
        with db.uow() as session:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            if not session.scalar(select(User.id).where(User.login == LOGIN)):
                add_user(session, LOGIN, PASSWORD)
            records = (
                ("Волкова", "Анна", 491, 0, "general"),
                ("Орлов", "Илья", 475, 0, "general"),
                ("Лебедева", "Мария", 462, 0, "general"),
                ("Петров", "Артём", 448, 0, "paid"),
                ("Соколова", "Вера", 432, 0, "paid"),
                ("Крылов", "Максим", 480, 1, "general"),
                ("Андреева", "Ольга", 416, 1, "paid"),
                ("Романова", "Елена", 479, 1, "general"),
            )
            for index, (surname, name, grade, direction, quota) in enumerate(records, 1):
                number = f"0009000{index:02}"
                if session.get(Applicant, number):
                    continue
                session.add(Applicant(number=number, surname=surname, first_name=name,
                                      profile={"Телефон": f"+700000000{index:02}", "Почта": f"demo{index}@example.invalid",
                                               "Тип документа ОУ": "Аттестат об основном общем образовании"}))
                session.flush()
                group = {"year": 2026, "campaign": "СПО", "direction": DIRECTIONS[direction],
                         "study_form": "Очная", "quota": quota}
                app = Application(**group, applicant_number=number, consent=True, total_score=grade,
                                  source={"Средний балл аттестата": str(grade / 100),
                                          "Дата получения документов": moscow_today().isoformat()})
                if index == 8:
                    app.status = "enrolled"
                    app.enrolled_at = datetime(2026, 9, 1, tzinfo=timezone.utc)
                    app.source = {**app.source, "enrollment_order": "ПК-ДЕМО-01"}
                session.add(app)
                if not session.scalar(select(SeatPlan.id).filter_by(**group)):
                    session.add(SeatPlan(**group, seats=2))
                if quota == "paid" and index in {4, 5}:
                    session.flush()
                    contract = create_contract(session, app.id, f"ПК-2026-{index:04}", LOGIN)
                    for stage in ("issued", "signed", "registered"):
                        update_contract(session, contract, LOGIN, stage=stage)
                    if index == 4:
                        update_contract(session, contract, LOGIN, paid=True)
            seed_extended_demo(session)
    finally:
        db.engine.dispose()


def seed_extended_demo(session):
    today = moscow_today().isoformat()
    people = [(f"0009000{index:02}", index) for index in range(1, 9)]
    for index in range(1, 93):
        number = f"000910{index:03}"
        person = session.get(Applicant, number)
        if person is None:
            woman = index % 2 == 0
            name_list = WOMEN if woman else MEN
            session.add(Applicant(
                number=number, surname=SURNAMES[index % len(SURNAMES)] + ("а" if woman else ""),
                first_name=name_list[(index // 2) % len(name_list)],
                patronymic=("Александровна" if woman else "Александрович") if index <= 48
                else ("Сергеевна" if woman else "Сергеевич"),
                profile={"Телефон": f"+70000001{index:03}", "Почта": f"spo-demo-{index:03}@example.invalid",
                         "Тип документа ОУ": "Аттестат об основном общем образовании"},
            ))
        people.append((number, index + 8))

    session.flush()
    plans = {
        (plan.direction, plan.quota) for plan in session.scalars(
            select(SeatPlan).filter_by(year=2026, campaign="СПО", study_form="Очная"))
    }
    for direction in CURRENT_DIRECTIONS:
        for quota, seats in (("general", 25), ("paid", 20)):
            if (direction, quota) not in plans:
                session.add(SeatPlan(year=2026, campaign="СПО", study_form="Очная",
                                     direction=direction, quota=quota, seats=seats))

    numbers = [number for number, _ in people]
    existing_apps = session.scalars(select(Application).where(
        Application.applicant_number.in_(numbers)).filter_by(year=2026, campaign="СПО").order_by(Application.id)).all()
    primary_apps = {}
    paid_apps = {}
    for app in existing_apps:
        primary_apps.setdefault(app.applicant_number, app)
        if app.quota == "paid" and app.status not in {"withdrawn", "rejected"}:
            paid_apps.setdefault(app.applicant_number, app)

    contracts = {c.application_id: c for c in session.scalars(select(Contract))}
    logged_calls = set(session.scalars(select(Call.application_id)))
    logged_details = set(session.scalars(select(ActivityEvent.detail).where(
        ActivityEvent.actor == LOGIN, ActivityEvent.object == "Договоры")))
    for number, index in people:
        app = paid_apps.get(number)
        if app is None:
            primary = primary_apps.get(number)
            direction = primary.direction if primary else CURRENT_DIRECTIONS[(index - 9) % len(CURRENT_DIRECTIONS)]
            grade = primary.total_score if primary else 315 + index * 29 % 185
            # A withdrawn application may already occupy this exact key.
            if any(a.applicant_number == number and a.direction == direction and a.quota == "paid"
                   and a.study_form == "Очная" for a in existing_apps):
                continue
            app = Application(
                applicant_number=number, year=2026, campaign="СПО", direction=direction, study_form="Очная",
                quota="paid", priority=2 if primary else 1, total_score=grade, consent=index % 3 != 0,
                source={"Средний балл аттестата": str(grade / 100), "Дата получения документов": today},
            )
            session.add(app)
            session.flush()
        contract = contracts.get(app.id)
        if contract is None:
            contract = create_contract(session, app.id, f"СПО-ДЕМО-{index:03}", LOGIN)
            for stage in ("issued", "signed", "registered")[:index % 4]:
                update_contract(session, contract, LOGIN, stage=stage)
            if contract.stage == "registered" and index % 8 == 3:
                update_contract(session, contract, LOGIN, paid=True)
        if app.id not in logged_calls:
            result, comment = CALL_RESULTS[index % len(CALL_RESULTS)]
            session.add(Call(application_id=app.id, result=result, comment=comment, actor=LOGIN))
        if contract.number not in logged_details:
            session.add(ActivityEvent(actor=LOGIN, action="Оформлен учебный договор",
                                      object="Договоры", detail=contract.number))
