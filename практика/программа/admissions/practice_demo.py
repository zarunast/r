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
CURRENT_DIRECTIONS = (
    "09.01.03 Оператор информационных систем и ресурсов",
    "15.01.22 Чертежник-конструктор",
    "09.02.11 Разработка и управление программным обеспечением",
    "15.02.17 Монтаж, техническое обслуживание, эксплуатация и ремонт промышленного оборудования (по отраслям)",
    "15.02.16 Технология машиностроения",
    "38.02.01 Экономика и бухгалтерский учёт (по отраслям)",
)
DIRECTIONS = (CURRENT_DIRECTIONS[2], CURRENT_DIRECTIONS[4])
LEGACY_DIRECTIONS = {
    "09.02.07 Информационные системы и программирование": DIRECTIONS[0],
    "15.02.14 Оснащение средствами автоматизации технологических процессов и производств (по отраслям)": CURRENT_DIRECTIONS[1],
}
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
                app = Application(**group, applicant_number=number, consent=True, total_score=grade * 100,
                                  source={"Средний балл аттестата": str(grade / 100),
                                          "Дата получения документов": moscow_today().isoformat()})
                if index == 8:
                    app.status = "enrolled"
                    app.enrolled_at = datetime(2026, 9, 1, tzinfo=timezone.utc)
                    app.source = {**app.source, "enrollment_order": "ПК-ДЕМО-01"}
                session.add(app)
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


def demo_contacts(number):
    digits = "".join(filter(str.isdecimal, str(number)))[-7:].zfill(7)
    languages = ("Английский", "Немецкий", "Французский", "Английский, немецкий")
    return {
        "Изучаемый язык": languages[int(digits) % len(languages)],
        "Телефоны родителей": f"Мать: +7002{digits}\nОтец: +7003{digits}",
    }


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
    numbers = [number for number, _ in people]
    for person in session.scalars(select(Applicant).where(Applicant.number.in_(numbers))):
        contacts = demo_contacts(person.number)
        if any(key not in person.profile for key in contacts):
            person.profile = {**contacts, **person.profile}
    existing_apps = session.scalars(select(Application).where(
        Application.applicant_number.in_(numbers)).filter_by(
            year=2026, campaign="СПО").order_by(Application.id)).all()
    app_keys = {(a.applicant_number, a.direction, a.quota, a.study_form) for a in existing_apps}
    paid_apps = {}
    primary_apps = {}
    for app in existing_apps:
        direction = LEGACY_DIRECTIONS.get(app.direction)
        key = (app.applicant_number, direction, app.quota, app.study_form)
        if direction and key not in app_keys:
            app.direction = direction
            app_keys.add(key)
        primary_apps.setdefault(app.applicant_number, app)
        if app.quota == "paid" and app.status not in {"withdrawn", "rejected"}:
            paid_apps.setdefault(app.applicant_number, app)

    plans = {(plan.direction, plan.quota): plan for plan in session.scalars(
        select(SeatPlan).filter_by(year=2026, campaign="СПО", study_form="Очная"))
    }
    for direction in CURRENT_DIRECTIONS:
        for quota, seats in (("general", 25), ("paid", 20)):
            if (direction, quota) not in plans:
                session.add(SeatPlan(year=2026, campaign="СПО", study_form="Очная",
                                     direction=direction, quota=quota, seats=seats))
    # Legacy plans may describe imported applications. Remove only unused demo defaults.
    session.flush()
    for (direction, quota), plan in plans.items():
        default_seats = {2} if direction.startswith("09.02.07 ") else {25 if quota == "general" else 20}
        if direction in LEGACY_DIRECTIONS and plan.seats in default_seats and not session.scalar(
            select(Application.id).filter_by(year=2026, campaign="СПО", direction=direction,
                                             quota=quota, study_form="Очная").limit(1)
        ):
            session.delete(plan)

    new_budget = []
    budget_numbers = {a.applicant_number for a in existing_apps if a.quota == "general"}
    for number, index in people[8:]:
        direction = CURRENT_DIRECTIONS[(index - 9) % len(CURRENT_DIRECTIONS)]
        if number in budget_numbers:
            continue
        grade = 315 + index * 29 % 185
        new_budget.append(Application(
            applicant_number=number, year=2026, campaign="СПО", direction=direction, study_form="Очная",
            quota="general", priority=1, total_score=grade * 100, consent=(index // 6) % 3 != 0,
            source={"Средний балл аттестата": str(grade / 100), "Дата получения документов": today},
        ))

    already_enrolled = {a.applicant_number for a in existing_apps if a.status == "enrolled"}
    for direction in CURRENT_DIRECTIONS:
        plan = plans.get((direction, "general"))
        occupied = sum(a.direction == direction and a.quota == "general" and a.status == "enrolled"
                       for a in existing_apps)
        available = max(0, (plan.seats if plan else 25) - occupied)
        candidates = sorted((a for a in new_budget if a.direction == direction and a.consent
                             and a.applicant_number not in already_enrolled),
                            key=lambda a: (-a.total_score, a.applicant_number))
        for app in candidates[:min(2, available)]:
            app.status = "enrolled"
            app.enrolled_at = datetime(2026, 9, 1, tzinfo=timezone.utc)
            app.source = {**app.source, "enrollment_order": "ПК-ДЕМО-02"}
    session.add_all(new_budget)
    session.flush()
    primary_apps.update({a.applicant_number: a for a in new_budget})

    contracts = {c.application_id: c for c in session.scalars(select(Contract))}
    logged_calls = set(session.scalars(select(Call.application_id)))
    logged_details = set(session.scalars(select(ActivityEvent.detail).where(
        ActivityEvent.actor == LOGIN, ActivityEvent.object == "Договоры")))
    for number, index in people:
        app = paid_apps.get(number)
        if app is None:
            primary = primary_apps.get(number)
            direction = primary.direction if primary else CURRENT_DIRECTIONS[(index - 9) % len(CURRENT_DIRECTIONS)]
            grade = primary.total_score if primary else (315 + index * 29 % 185) * 100
            # A withdrawn application may already occupy this exact key.
            if (number, direction, "paid", "Очная") in app_keys:
                continue
            app = Application(
                applicant_number=number, year=2026, campaign="СПО", direction=direction, study_form="Очная",
                quota="paid", priority=2 if primary else 1, total_score=grade, consent=index % 3 != 0,
                source={"Средний балл аттестата": str(grade / 10_000), "Дата получения документов": today},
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
