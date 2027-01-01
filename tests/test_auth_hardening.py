import asyncio
import json
import sqlite3
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from multiprocessing import get_context

import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import auth_store
from api.main import create_app
from auth_rate_limit import AuthRateLimiter, Bucket, RateLimitCapacityError
from ops_monitoring.metrics import aggregate, read_events
from settings import FRONTEND_ORIGIN, TRACE_SWITCHES, AuthSettings


SECRET = bytes.fromhex("a3" * 32)
PASSWORD = "synthetic-password-123"
NOW = 101
ORIGIN = FRONTEND_ORIGIN


def credentials(email="owner@example.com", password=PASSWORD):
    return {"email": email, "password": password}


def client_for(app, address="192.0.2.10", *, origin=ORIGIN):
    return TestClient(app, base_url="https://testserver", client=(address, 50000), headers={"Origin": origin})


def set_limits(monkeypatch, *, account=2, source=4, registration=2):
    monkeypatch.setenv("AUTH_LOGIN_ACCOUNT_LIMIT", str(account))
    monkeypatch.setenv("AUTH_LOGIN_SOURCE_LIMIT", str(source))
    monkeypatch.setenv("AUTH_LOGIN_WINDOW_SECONDS", "60")
    monkeypatch.setenv("AUTH_REGISTER_SOURCE_LIMIT", str(registration))
    monkeypatch.setenv("AUTH_REGISTER_WINDOW_SECONDS", "60")


def consume_in_process(path):
    limiter = AuthRateLimiter(path, secret=SECRET, max_buckets=10, clock=lambda: NOW)
    return [limiter.consume(Bucket("login:account", "synthetic", 11, 60)) for _ in range(8)]


def test_limits_are_atomic_across_connections_and_processes(tmp_path):
    path = tmp_path / "limits.sqlite3"
    limiter = AuthRateLimiter(path, secret=SECRET, max_buckets=10, clock=lambda: NOW)
    buckets = (Bucket("login:account", "synthetic", 7, 60), Bucket("login:source", "192.0.2.7", 12, 60))
    with ThreadPoolExecutor(max_workers=8) as pool:
        admitted = list(pool.map(lambda _: limiter.consume(*buckets), range(25)))
    assert admitted.count(None) == 7
    assert admitted.count(19) == 18
    with auth_store.connect(path) as conn:
        rows = conn.execute("SELECT bucket_digest, attempts FROM auth_rate_limits").fetchall()
        assert sorted(row["attempts"] for row in rows) == [7, 7]
        assert all(isinstance(row["bucket_digest"], bytes) and len(row["bucket_digest"]) == 32 for row in rows)

    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        results = [value for group in pool.map(consume_in_process, [path] * 3) for value in group]
    assert results.count(None) == 4  # The processes share the seven existing attempts.
    assert results.count(19) == 20


def test_window_expiry_normalization_and_restart_without_extending_cooldown(tmp_path, monkeypatch):
    set_limits(monkeypatch)
    first = create_app(tmp_path)
    with client_for(first) as client:
        first.state.auth_rate_limiter.clock = lambda: NOW
        assert client.post("/auth/register", json=credentials()).status_code == 201
        assert client.post("/auth/login", json=credentials("OWNER@EXAMPLE.COM", "wrong")).status_code == 401
        assert client.post("/auth/login", json=credentials(password="wrong")).status_code == 401
    restarted = create_app(tmp_path)
    with client_for(restarted, "192.0.2.11") as client:
        limiter = restarted.state.auth_rate_limiter
        limiter.clock = lambda: NOW
        denied = client.post("/auth/login", json=credentials())
        assert denied.status_code == 429 and denied.headers["Retry-After"] == "19"
        assert "retry-after" in denied.headers["Access-Control-Expose-Headers"].casefold()
        assert "set-cookie" not in denied.headers
        assert client.get("/auth/me").status_code == 401
        limiter.clock = lambda: 119
        assert client.post("/auth/login", json=credentials()).headers["Retry-After"] == "1"
        limiter.clock = lambda: 120
        assert client.post("/auth/login", json=credentials()).status_code == 200


def test_source_limit_isolated_from_other_sources_and_registration(tmp_path, monkeypatch):
    set_limits(monkeypatch, source=2, registration=1)
    app = create_app(tmp_path)
    with client_for(app) as first, client_for(app, "192.0.2.11") as second:
        app.state.auth_rate_limiter.clock = lambda: NOW
        assert first.post("/auth/register", json=credentials()).status_code == 201
        denied = first.post("/auth/register", json=credentials("second@example.com"))
        assert denied.status_code == 429 and denied.headers["Retry-After"] == "19"
        assert second.post("/auth/register", json=credentials("second@example.com")).status_code == 201
        assert first.post("/auth/login", json=credentials()).status_code == 200
        session = first.cookies.get("session_token")
        assert first.post("/auth/login", json=credentials("unknown@example.com")).status_code == 401
        assert first.post("/auth/login", json=credentials("another@example.com")).status_code == 429
        assert first.cookies.get("session_token") == session
        assert first.get("/auth/me").status_code == 200
        assert first.get("/applications").json() == []
        assert second.post("/auth/login", json=credentials("second@example.com")).status_code == 200
    with auth_store.connect(app.state.auth_db_path) as conn:
        buckets = conn.execute("SELECT * FROM auth_rate_limits").fetchall()
        assert all(set(row.keys()) == {"bucket_digest", "expires_at", "attempts"} for row in buckets)
        assert all(b"example.com" not in row["bucket_digest"] and b"192.0.2" not in row["bucket_digest"] for row in buckets)


def test_capacity_never_drops_live_buckets_and_cleanup_releases_space(tmp_path):
    now = NOW
    limiter = AuthRateLimiter(tmp_path / "limits.db", secret=SECRET, max_buckets=1, clock=lambda: now)
    first = Bucket("register:source", "192.0.2.1", 1, 60)
    second = Bucket("register:source", "192.0.2.2", 1, 60)
    assert limiter.consume(first) is None
    with pytest.raises(RateLimitCapacityError):
        limiter.consume(second)
    assert limiter.consume(first) == 19
    now = 120
    assert limiter.consume(second) is None
    with auth_store.connect(limiter.db_path) as conn:
        assert conn.execute("SELECT count(*) FROM auth_rate_limits").fetchone()[0] == 1


def test_development_key_is_generated_once_per_database(tmp_path):
    path = tmp_path / "limits.db"
    bucket = Bucket("login:source", "synthetic", 1, 60)
    first = AuthRateLimiter(path, secret=None, max_buckets=2, clock=lambda: NOW)
    assert first.consume(bucket) is None
    successor = AuthRateLimiter(path, secret=None, max_buckets=2, clock=lambda: NOW)
    assert successor.consume(bucket) == 19


@pytest.mark.parametrize("missing_limiter", [False, True])
def test_limiter_failure_is_fail_closed_for_login_and_register(tmp_path, monkeypatch, missing_limiter):
    app = create_app(tmp_path)
    with client_for(app) as client:
        if missing_limiter:
            del app.state.auth_rate_limiter
        else:
            with auth_store.connect(app.state.auth_db_path) as conn:
                conn.execute("DROP TABLE auth_rate_limits")

        def should_not_hash(*args, **kwargs):
            pytest.fail("Credential work ran despite limiter storage failure")

        monkeypatch.setattr("api.auth_routes.authenticate_user", should_not_hash)
        monkeypatch.setattr("api.auth_routes.create_user", should_not_hash)
        for path in ("/auth/login", "/auth/register"):
            response = client.post(path, json=credentials())
            assert response.status_code == 503
            assert response.json() == {"detail": "Authentication is temporarily unavailable."}
            assert "set-cookie" not in response.headers


def test_untrusted_origin_and_forwarding_cannot_mutate_auth_state(tmp_path, monkeypatch):
    set_limits(monkeypatch, account=1, source=1)
    app = create_app(tmp_path)
    wrapped = ProxyHeadersMiddleware(app, trusted_hosts=["127.0.0.1"])
    with client_for(wrapped, "127.0.0.1") as client:
        app.state.auth_rate_limiter.clock = lambda: NOW
        for path in ("/auth/login", "/auth/register"):
            assert client.post(path, json=credentials(), headers={"Origin": "https://other.example"}).status_code == 403
            assert client.post(path, json=credentials(), headers={"X-Forwarded-For": "198.51.100.7"}).status_code == 403
        with auth_store.connect(app.state.auth_db_path) as conn:
            for table in ("users", "sessions", "auth_rate_limits"):
                assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        assert client.post("/auth/login", json=credentials()).status_code == 401
        assert client.post("/auth/login", json=credentials("other@example.com")).status_code == 429


def test_trusted_proxy_requires_exact_peer_and_single_client_ip(tmp_path, monkeypatch):
    set_limits(monkeypatch, source=1)
    monkeypatch.setenv("AUTH_TRUSTED_PROXY_IPS", "192.0.2.10")
    with pytest.raises(RuntimeError, match="api.server"):
        with client_for(create_app(tmp_path)):
            pass
    app = create_app(tmp_path, uses_socket_peer=True)
    with client_for(app) as proxy, client_for(app, "192.0.2.20") as direct:
        app.state.auth_rate_limiter.clock = lambda: NOW
        assert direct.post("/auth/login", json=credentials(), headers={"X-Forwarded-For": "198.51.100.7"}).status_code == 403
        assert proxy.post("/auth/login", json=credentials()).status_code == 400
        assert proxy.post("/auth/login", json=credentials(), headers={
            "X-Forwarded-For": "198.51.100.7, 192.0.2.10",
        }).status_code == 400
        assert proxy.post("/auth/login", json=credentials(), headers=[
            ("X-Forwarded-For", "198.51.100.7"), ("X-Forwarded-For", "198.51.100.8"),
        ]).status_code == 400
        for address, expected in (("198.51.100.7", 401), ("::ffff:198.51.100.7", 429), ("198.51.100.8", 401)):
            assert proxy.post("/auth/login", json=credentials(), headers={"X-Forwarded-For": address}).status_code == expected


def test_unknown_account_uses_dummy_and_same_public_failure(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    with client_for(app) as client:
        assert client.post("/auth/register", json=credentials()).status_code == 201
        verified = []
        verify = auth_store.password_hasher.verify

        def spy(password, stored_hash):
            verified.append(stored_hash)
            return verify(password, stored_hash)

        monkeypatch.setattr(auth_store.password_hasher, "verify", spy)
        wrong = client.post("/auth/login", json=credentials(password="wrong"))
        unknown = client.post("/auth/login", json=credentials("absent@example.com", "wrong"))
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json() == {"detail": "Invalid email or password"}
        assert len(verified) == 2 and verified[0] != verified[1] == auth_store._dummy_hash
        assert "set-cookie" not in wrong.headers and "set-cookie" not in unknown.headers


def test_legacy_password_and_new_registration_rules(tmp_path):
    app = create_app(tmp_path)
    with client_for(app) as client:
        old = credentials("legacy@example.com", "legacy-pass!")
        auth_store.create_user(old["email"], old["password"], db_path=app.state.auth_db_path)
        assert client.post("/auth/login", json=old).status_code == 200
        for invalid in ("a" * 14, "a" * 129):
            assert client.post("/auth/register", json=credentials("new@example.com", invalid)).status_code == 422
        for length in (15, 128):
            new = credentials(f"new-{length}@example.com", "🙂" * length)
            assert client.post("/auth/register", json=new).status_code == 201
            assert client.post("/auth/login", json=new).status_code == 200


def test_large_body_rejected_with_and_without_content_length(tmp_path, monkeypatch):
    app = create_app(tmp_path)

    def should_not_authenticate(*args, **kwargs):
        pytest.fail("Oversized authentication request reached the store")

    monkeypatch.setattr("api.auth_routes.authenticate_user", should_not_authenticate)
    monkeypatch.setattr("api.auth_routes.create_user", should_not_authenticate)
    with client_for(app) as client:
        for path in ("/auth/login", "/auth/register"):
            response = client.post(path, json=credentials(password="x" * 8192))
            assert response.status_code == 413
            assert response.headers["Cache-Control"] == "no-store"

        async def chunked_exchange():
            replies = []
            messages = iter([
                {"type": "http.request", "body": b"x" * 4096, "more_body": True},
                {"type": "http.request", "body": b"x" * 4097, "more_body": False},
            ])

            async def receive():
                return next(messages)

            async def send(message):
                replies.append(message)

            await app({
                "type": "http", "path": "/auth/login", "raw_path": b"/auth/login", "method": "POST",
                "scheme": "https", "headers": [(b"origin", ORIGIN.encode())], "query_string": b"",
                "client": ("192.0.2.10", 50000), "server": ("testserver", 443),
            }, receive, send)
            return replies

        replies = asyncio.run(chunked_exchange())
        assert replies[0]["status"] == 413
        with auth_store.connect(app.state.auth_db_path) as conn:
            assert conn.execute("SELECT count(*) FROM auth_rate_limits").fetchone()[0] == 0


PRODUCTION = {
    "APP_ENV": "production", "FRONTEND_ORIGIN": "https://jobs.example.com",
    "API_ORIGIN": "https://api.example.com", "AUTH_COOKIE_SECURE": "true",
    "AUTH_RATE_LIMIT_SECRET": SECRET.hex(),
}


@pytest.mark.parametrize(("key", "value"), [
    ("FRONTEND_ORIGIN", ""), ("API_ORIGIN", "http://api.example.com"), ("FRONTEND_ORIGIN", "*"),
    ("FRONTEND_ORIGIN", "https://jobs.example.com/private"), ("API_ORIGIN", "https://user@api.example.com"),
    ("AUTH_COOKIE_SECURE", "false"), ("AUTH_RATE_LIMIT_SECRET", ""), ("AUTH_RATE_LIMIT_SECRET", "placeholder"),
    ("API_DOCS_ENABLED", "true"), ("LANGSMITH_TRACING", "true"), ("LANGSMITH_OTEL_ENABLED", "1"),
    ("AUTH_TRUSTED_PROXY_IPS", "*"), ("AUTH_LOGIN_ACCOUNT_LIMIT", "0"),
])
def test_production_rejects_unsafe_configuration(key, value):
    with pytest.raises(ValueError):
        AuthSettings.from_env({**PRODUCTION, key: value})


@pytest.fixture
def production_environment(monkeypatch):
    for key, value in {**PRODUCTION, "API_DOCS_ENABLED": "false"}.items():
        monkeypatch.setenv(key, value)


@pytest.mark.parametrize("switch", TRACE_SWITCHES)
def test_production_app_rejects_each_external_tracing_switch(tmp_path, production_environment, monkeypatch, switch):
    monkeypatch.setenv(switch, "true")
    with pytest.raises(ValueError, match="Production requires external tracing to be disabled"):
        create_app(tmp_path)


def test_production_keeps_secure_cookie_and_exact_origin_and_hides_docs(tmp_path, production_environment):
    app = create_app(tmp_path)
    with client_for(app, origin=PRODUCTION["FRONTEND_ORIGIN"]) as client:
        assert client.get("/health").status_code == 200
        assert all(client.get(path).status_code == 404 for path in ("/docs", "/redoc", "/openapi.json"))
        assert client.post("/auth/register", json=credentials()).status_code == 201
        response = client.post("/auth/login", json=credentials())
        assert response.status_code == 200
        assert all(field in response.headers["Set-Cookie"].casefold() for field in ("secure", "httponly", "samesite=strict"))
        assert response.headers["Access-Control-Allow-Origin"] == PRODUCTION["FRONTEND_ORIGIN"]
        denied = client.post("/auth/logout", headers={"Origin": "https://jobs.other.example"})
        assert denied.status_code == 403 and "Access-Control-Allow-Origin" not in denied.headers
        assert client.get("/auth/me").status_code == 200


def test_auth_telemetry_contains_only_safe_counts(tmp_path, monkeypatch):
    set_limits(monkeypatch, account=2, registration=1)
    logs = tmp_path / "telemetry"
    app = create_app(tmp_path / "app", telemetry_dir=logs)
    with client_for(app) as client:
        app.state.auth_rate_limiter.clock = lambda: NOW
        assert client.get("/auth/me").status_code == 401
        assert client.post("/auth/register", json=credentials()).status_code == 201
        assert client.post("/auth/register", json=credentials("other@example.com")).status_code == 429
        assert client.post("/auth/login", json=credentials(password="wrong")).status_code == 401
        assert client.post("/auth/login", json=credentials()).status_code == 200
        token = client.cookies.get("session_token")
        assert client.post("/auth/login", json=credentials()).status_code == 429
        assert client.post("/auth/logout").status_code == 204
        with auth_store.connect(app.state.auth_db_path) as conn:
            conn.execute("DROP TABLE auth_rate_limits")
        assert client.post("/auth/login", json=credentials()).status_code == 503
    events, parsing = read_events(logs)
    assert parsing["malformed"] == 0
    now = datetime.now(timezone.utc)
    report = aggregate(events, since=now - timedelta(minutes=5), until=now, operation="auth")
    assert report["overall"]["auth_events"] == dict.fromkeys((
        "login_succeeded", "login_failed", "login_throttled", "registration_throttled",
        "session_validation_failed", "logout", "rate_limiter_unavailable",
    ), 1)
    telemetry = json.dumps([event.model_dump(mode="json") for event in events])
    assert all(value not in telemetry for value in ("owner@example.com", "192.0.2.10", PASSWORD, token))
