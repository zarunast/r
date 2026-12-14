from io import BytesIO
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from admissions.api import create_app
from admissions.security import add_user


def test_college_workflow(tmp_path):
    app = create_app(f"sqlite:///{tmp_path}/college.sqlite3", jwt_secret="college-test-key-" * 4)
    with TestClient(app, client=("127.0.0.1", 12345)) as client:
        with app.state.db.uow() as session:
            add_user(session, "secretary", "testing-password")
        token = client.post("/auth/token", data={"username": "secretary", "password": "testing-password"}).json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        spreadsheet = Path("demo/Заявления_СПО.xlsx")
        response = client.post("/imports/epgu?year=2026", files={"file": (spreadsheet.name, spreadsheet.read_bytes())})
        assert response.json()["errors"] == []
        assert response.json()["new_applications"] == 2
        group = {"year": 2026, "campaign": "СПО", "study_form": "Очная",
                 "direction": "09.02.07 Информационные системы и программирование"}
        application = client.get("/applicants/000900021").json()["applications"][0]
        ranked = client.get("/rankings", params=group).json()["lists"]["general"]
        assert ranked[0]["score"] == 4.83
        endpoint = f"/applications/{application['id']}"
        assert client.patch(endpoint, json={"certificate_average": "5,01"}).status_code == 400
        assert client.patch(endpoint, json={"certificate_average": "4,91235"}).json()["total_score"] == 49124
        order = {"order_number": "ПК-01", "enrolled_at": "2026-09-01"}
        assert client.post(endpoint + "/enroll", json=order).status_code == 400
        assert client.put("/seat-plans", json={**group, "quota": "general", "seats": 1}).status_code == 200
        assert client.post(endpoint + "/enroll", json=order).json()["status"] == "enrolled"
        assert client.get("/exports/1c?year=2026").json()["students"][0]["applicant_number"] == "000900021"

        paid = client.get("/applicants/000900022").json()["applications"][0]
        contract = client.post("/contracts", json={"application_id": paid["id"], "number": "ПК-002"}).json()
        word = client.get(f"/contracts/{contract['id']}/document")
        doc = Document(BytesIO(word.content))
        assert "Федотов Кирилл" in doc.element.xml and "ДОПОЛНИТЕЛЬНОЕ СОГЛАШЕНИЕ" in doc.element.xml
        assert "{{" not in doc.element.xml

        manual = {**group, "certificate_average": "4.72", "applicant_number": "000900023"}
        assert client.post("/registry", json={
            "applicant": {"number": "000900023", "surname": "Волкова", "first_name": "Анна"},
            "application": manual,
        }).status_code == 201


def test_registered_enrollment_order_document(tmp_path, monkeypatch):
    from admissions import practice_demo

    url = f"sqlite:///{tmp_path}/practice.sqlite3"
    monkeypatch.setattr(practice_demo, "URL", url)
    practice_demo.seed()
    app = create_app(url, jwt_secret="college-report-key-" * 4)
    request = {"year": 2026, "order_number": "ПК-ДЕМО-01", "order_date": "2026-08-20",
               "protocol_number": "9", "protocol_date": "2026-08-18"}
    with TestClient(app, client=("127.0.0.1", 12345)) as client:
        assert client.post("/reports/enrollment-order", json=request).status_code == 401
        token = client.post("/auth/token", data={"username": practice_demo.LOGIN,
                                                "password": practice_demo.PASSWORD}).json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        assert client.get("/reports/enrollment-orders?year=2026").json() == ["ПК-ДЕМО-01", "ПК-ДЕМО-02"]
        assert client.post("/reports/enrollment-order", json={**request, "order_number": "Нет"}).status_code == 404
        response = client.post("/reports/enrollment-order", json=request)
        assert response.status_code == 200
        document = Document(BytesIO(response.content))
        paragraphs = "\n".join(p.text for p in document.paragraphs)
        assert "ПРИКАЗЫВАЮ" in paragraphs and "ПК-ДЕМО-01 от 20.08.2026" in paragraphs
        assert "01.09.2026" in paragraphs and "Итого по приложению: 1" in paragraphs
        assert [c.text for c in document.tables[0].rows[1].cells] == ["1.", "ЕПГУ 000900008", "4,7900"]
        assert client.get("/applicants/000900008").json()["applications"][0]["status"] == "enrolled"

        all_orders = client.post("/reports/enrollment-order", json={
            **request, "order_number": "ПК-СВОДНЫЙ", "all_enrolled": True,
        })
        assert all_orders.status_code == 200
        consolidated = Document(BytesIO(all_orders.content))
        assert sum(len(table.rows) - 1 for table in consolidated.tables) == 13

        groups = client.get("/catalog/groups?year=2026").json()
        assert {group["direction"] for group in groups} == set(practice_demo.CURRENT_DIRECTIONS)
        ranked_people = set()
        for group in groups:
            rankings = client.get("/rankings", params={"year": 2026, **group}).json()
            assert rankings["campaign_participants"] == 100
            assert rankings["lists"]["general"]
            ranked_people.update(row["applicant_number"] for rows in rankings["lists"].values() for row in rows)
        assert len(ranked_people) == 100

        history = client.get("/calls/history?year=2026").json()
        assert len(history) == 100 and all(row["full_name"] and row["phone"] for row in history)

        from openpyxl import load_workbook

        ranked_report = client.get("/reports/ranking", params={"year": 2026, **groups[0], "quota": "general"})
        workbook = load_workbook(BytesIO(ranked_report.content))
        assert workbook.active["C1"].value == "Средний балл аттестата"
        assert workbook.active["D2"].value == "Основной конкурс"
        accounting = client.get("/reports/accounting?year=2026")
        workbook = load_workbook(BytesIO(accounting.content))
        assert workbook.active["A1"].value == "Номер договора"
        assert workbook.active["E2"].value in {"Подтверждена", "Не подтверждена"}
        summary = list(workbook["Сводка оплат"].values)
        assert summary[0] == ("Направление", "Договоров", "Оплачено", "Ожидает оплаты", "Отменено")
        assert summary[-1][0:2] == ("Итого", 100)
        assert summary[-1][1] == sum(summary[-1][2:])
        assert len(summary[1:-1]) >= 2
        filtered = client.get("/registry", params={"year": 2026, "consent_only": True, "limit": 100}).json()
        unfiltered = client.get("/registry", params={"year": 2026, "limit": 100}).json()
        assert 0 < filtered["total"] < unfiltered["total"]
        for person in filtered["items"]:
            applications = client.get(f"/applicants/{person['number']}").json()["applications"]
            assert any(a["year"] == 2026 and a["consent"] for a in applications)



def test_practice_demo_counts_and_preserves_edits(tmp_path):
    from sqlalchemy import func, select

    from admissions.db import Database
    from admissions.models import ActivityEvent, Applicant, Application, Call, Contract, ContractEvent, SeatPlan, User
    from admissions.practice_demo import seed

    url = f"sqlite:///{tmp_path}/practice.sqlite3"
    seed(url)
    db = Database(url)
    with db.uow() as session:
        candidate = session.get(Applicant, "000910001")
        candidate.first_name = "Изменено вручную"
    seed(url)
    with db.uow() as session:
        expected = {
            Applicant: 100, Application: 197, Contract: 100, Call: 100,
            ContractEvent: 269, ActivityEvent: 100, SeatPlan: 12, User: 1,
        }
        assert {model: session.scalar(select(func.count()).select_from(model)) for model in expected} == expected
        assert session.get(Applicant, "000910001").first_name == "Изменено вручную"
        assert not session.scalar(select(func.count()).select_from(Contract).join(Application).where(Application.quota != "paid"))
    db.engine.dispose()


def test_expanded_college_list_preserves_first_priority_and_missing_grade(tmp_path):
    import pytest
    from openpyxl import Workbook

    from admissions.db import Database
    from admissions.importer import import_epgu

    book = Workbook()
    sheet = book.active
    sheet.append(["Приемная кампания: Приемная компания СПО 2025"])
    sheet.append(["№ заявления", "Фамилия", "Имя", "Средний балл (9 кл)", "Форма обучения",
                  "Основа обучения", "Состояние заявления студента", "Специальность №1", "Специальность №2"])
    direction = "09.02.11 Разработка и управление программным обеспечением"
    sheet.append(["25_001", "Тестова", "Анна", None, "Очная форма обучения",
                  "Бюджетное финансирование", "Получено", direction, direction])
    path = tmp_path / "expanded.xlsx"
    book.save(path)
    url = f"sqlite:///{tmp_path}/college.sqlite3"
    db = Database(url)
    db.create_schema()
    with pytest.raises(ValueError, match="кампания СПО 2025"):
        import_epgu(db, path, 2026)
    result = import_epgu(db, path, 2025)
    assert result.errors == []
    assert result.new_applications == 1
    assert import_epgu(db, path, 2025).unchanged_applications == 1

    app = create_app(url, jwt_secret="college-test-key-" * 4)
    with TestClient(app, client=("127.0.0.1", 12345)) as client:
        with app.state.db.uow() as session:
            add_user(session, "secretary", "testing-password")
        token = client.post("/auth/token", data={"username": "secretary",
                                                 "password": "testing-password"}).json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        rows = client.get("/registry", params={"year": 2025}).json()["items"]
        assert rows[0]["best_score"] is None
        application = client.get("/applicants/25_001").json()["applications"][0]
        assert application["priority"] == 1
        assert application["source"]["Состояние заявления студента"] == "Получено"
