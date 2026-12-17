from fastapi.testclient import TestClient

from app import auth
from app.main import app


def test_off_without_a_password(data_dir, monkeypatch):
    monkeypatch.delenv("WORLDBUILDER_PASSWORD", raising=False)
    with TestClient(app) as client:
        assert client.get("/", follow_redirects=False).status_code == 200


def test_password_gates_everything(data_dir, monkeypatch):
    monkeypatch.setenv("WORLDBUILDER_PASSWORD", "hunter2")
    with TestClient(app) as client:
        page = client.get("/types", follow_redirects=False)
        assert page.status_code == 303 and page.headers["location"].startswith("/login?next=%2Ftypes")
        assert client.get("/api/worlds", follow_redirects=False).status_code == 401
        assert client.post("/api/worlds", json={}, follow_redirects=False).status_code == 401
        assert client.get("/healthz").status_code == 200
        assert client.get("/login").status_code == 200

        wrong = client.post("/login", data={"password": "nope", "next": "/"}, follow_redirects=False)
        assert wrong.status_code == 401 and auth.COOKIE not in client.cookies

        right = client.post("/login", data={"password": "hunter2", "next": "/types"}, follow_redirects=False)
        assert right.status_code == 303 and right.headers["location"] == "/types"
        assert client.get("/", follow_redirects=False).status_code == 200

        client.get("/logout")
        client.cookies.clear()
        assert client.get("/", follow_redirects=False).status_code == 303


def test_next_stays_on_this_site(data_dir, monkeypatch):
    monkeypatch.setenv("WORLDBUILDER_PASSWORD", "hunter2")
    with TestClient(app) as client:
        response = client.post("/login", data={"password": "hunter2", "next": "//evil.example"}, follow_redirects=False)
        assert response.headers["location"] == "/"


def test_tokens(monkeypatch):
    monkeypatch.setenv("WORLDBUILDER_PASSWORD", "hunter2")
    token = auth.make_token(now=1000)
    assert auth.valid_token(token, now=1000 + 60)
    assert not auth.valid_token(token, now=1000 + auth.MAX_AGE + 1)
    assert not auth.valid_token(token[:-1] + ("0" if token[-1] != "0" else "1"), now=1001)
    monkeypatch.setenv("WORLDBUILDER_PASSWORD", "changed")
    assert not auth.valid_token(token, now=1001)
