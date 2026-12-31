import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from auth_store import connect
from conftest import sign_in
from settings import FRONTEND_ORIGIN


def test_session_rotation_revocation_expiry_and_safe_fields(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app, base_url="https://testserver", headers={"Origin": FRONTEND_ORIGIN}) as client:
        public = sign_in(client, "owner@example.com")
        assert set(public) == {"id", "email"}
        original = client.cookies.get("session_token")
        credentials = {"email": "owner@example.com", "password": "synthetic-password-123"}
        duplicate = client.post("/auth/register", json=credentials)
        assert duplicate.status_code == 409
        assert client.post("/auth/login", json={**credentials, "password": "wrong"}).status_code == 401
        assert client.post("/auth/login", json={**credentials, "email": "absent@example.com"}).status_code == 401

        response = client.post("/auth/login", json=credentials)
        assert response.status_code == 200
        assert client.cookies.get("session_token") != original
        cookie = response.headers["set-cookie"].lower()
        assert all(setting in cookie for setting in ("httponly", "secure", "samesite=strict"))
        assert client.get("/auth/me", headers={"Cookie": f"session_token={original}"}).status_code == 401
        assert client.get("/auth/me", headers={"X-Expected-User": "obsolete"}).status_code == 401

        with connect(app.state.auth_db_path) as conn:
            row = conn.execute("SELECT token_hash FROM sessions").fetchone()
            assert len(row["token_hash"]) == 64
            assert row["token_hash"] != client.cookies.get("session_token")
            conn.execute("UPDATE sessions SET expires_at = 0")
        assert client.get("/auth/me").status_code == 401

        sign_in(client, "owner@example.com", register=False)
        token = client.cookies.get("session_token")
        response = client.post("/auth/logout")
        assert response.status_code == 204 and response.content == b""
        assert client.get("/auth/me", headers={"Cookie": f"session_token={token}"}).status_code == 401


@pytest.mark.parametrize(("method", "url", "body"), [
    ("POST", "/auth/register", {}),
    ("POST", "/auth/login", {}),
    ("POST", "/auth/logout", None),
    ("POST", "/chat", {"message": "Hello"}),
    ("POST", "/chat/stream", {"message": "Hello"}),
    ("POST", "/chat/00000000-0000-0000-0000-000000000000/approve", {}),
    ("POST", "/chat/00000000-0000-0000-0000-000000000000/approve/stream", {}),
    ("POST", "/jobs/search", {}),
    ("PUT", "/profile", {}),
    ("PUT", "/profile/preferences", {}),
    ("POST", "/profile/parse-resume", None),
    ("PATCH", "/alerts/1/read", None),
    ("POST", "/watches", {"criteria": {}}),
    ("PUT", "/watches/test", {"criteria": {}}),
    ("DELETE", "/watches/test", None),
])
def test_mutations_reject_untrusted_origins(api_client, method, url, body):
    response = api_client.request(method, url, json=body, headers={"Origin": "https://other.example"})
    assert response.status_code == 403


def test_protected_reads_and_stream_require_session_and_origin(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        for url in ("/auth/me", "/profile", "/jobs", "/applications", "/alerts", "/watches"):
            assert client.get(url).status_code == 401
        response = client.post("/chat/stream", json={"message": "Hello"}, headers={"Origin": FRONTEND_ORIGIN})
        assert response.status_code == 401
        assert client.post("/auth/logout").status_code == 403
        assert client.post("/auth/logout", headers=[
            ("Origin", FRONTEND_ORIGIN), ("Origin", "https://other.example"),
        ]).status_code == 403
        assert client.post("/auth/login", headers={"Origin": FRONTEND_ORIGIN}, json={
            "email": {"unsafe": "redact-this"}, "password": {"unsafe": "redact-this"},
        }).status_code == 422
        response = client.post("/auth/login", headers={"Origin": FRONTEND_ORIGIN}, json={
            "email": {}, "password": {"unsafe": "redact-this"},
        })
        assert "redact-this" not in response.text
