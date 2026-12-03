from fastapi.testclient import TestClient

from admissions.db import Database
from admissions.security import issue_invitation
from admissions.unified import college_module, create_app


def test_unified_registration_and_token_isolation(tmp_path, monkeypatch):
    university_url = f"sqlite:///{tmp_path}/university.sqlite3"
    college_url = f"sqlite:///{tmp_path}/college.sqlite3"
    monkeypatch.setenv("DATABASE_URL", university_url)
    monkeypatch.setenv("SPO_DATABASE_URL", college_url)
    monkeypatch.setenv("JWT_SECRET", "test-unified-contours-key-" * 3)
    app = create_app()
    university_db = Database(university_url)
    college_db = college_module("db").Database(college_url)
    with TestClient(app, client=("127.0.0.1", 12345)) as client:
        with university_db.uow() as session:
            university_code = issue_invitation(session, "editor")
        with college_db.uow() as session:
            college_code = college_module("security").issue_invitation(session, "operator")

        home = client.get("/")
        assert home.status_code == 200 and "/vuz?mode=register" in home.text and "/spo/?mode=register" in home.text
        fields = {"username": "shared-name", "password": "unified-test-password"}
        assert client.post("/spo/auth/register", json={
            **fields, "role": "operator", "invitation": university_code,
        }).status_code == 400
        assert client.post("/auth/register", json={
            **fields, "role": "editor", "invitation": university_code,
        }).status_code == 201
        assert client.post("/spo/auth/register", json={
            **fields, "role": "operator", "invitation": college_code,
        }).status_code == 201
        tokens = [client.post(prefix + "/auth/token", data=fields).json()["access_token"] for prefix in ("", "/spo")]
        for token, own, other in zip(tokens, ("", "/spo"), ("/spo", "")):
            auth = {"Authorization": f"Bearer {token}"}
            assert client.get(own + "/auth/me", headers=auth).status_code == 200
            assert client.get(other + "/auth/me", headers=auth).status_code == 401
    university_db.engine.dispose()
    college_db.engine.dispose()
