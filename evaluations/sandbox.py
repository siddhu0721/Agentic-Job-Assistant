"""Fresh application storage and fail-closed I/O guards inside a case worker."""

import os
import socket
import sys
from contextlib import ExitStack
from pathlib import Path
from threading import local
from unittest.mock import patch


MODEL_HOST = "generativelanguage.googleapis.com"
ORIGIN = "https://evaluation.example.com"


class IsolationError(RuntimeError):
    pass


def worker_environment(mode="scripted"):
    env = dict(os.environ)
    for name in (
        "LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2",
        "LANGSMITH_OTEL_ENABLED", "GOOGLE_GENAI_USE_VERTEXAI",
    ):
        env[name] = "false"
    # Empty values also prevent dotenv from restoring proxy or endpoint overrides.
    for name in (
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy",
        "GOOGLE_GEMINI_BASE_URL", "GOOGLE_VERTEX_BASE_URL", "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION", "LANGSMITH_RUNS_ENDPOINTS",
    ):
        env[name] = ""
    env["NO_PROXY"] = "*"
    env.update(
        APP_ENV="development", AUTH_RATE_LIMIT_SECRET="ab" * 32,
        AUTH_COOKIE_SECURE="true", API_DOCS_ENABLED="true", AUTH_TRUSTED_PROXY_IPS="",
        AUTH_LOGIN_ACCOUNT_LIMIT="10", AUTH_LOGIN_SOURCE_LIMIT="30", AUTH_LOGIN_WINDOW_SECONDS="900",
        AUTH_REGISTER_SOURCE_LIMIT="5", AUTH_REGISTER_WINDOW_SECONDS="3600", AUTH_RATE_LIMIT_MAX_BUCKETS="50000",
    )
    env["TAVILY_API_KEY"] = "synthetic-evaluation-key"
    env["PYTHONIOENCODING"] = "utf-8"
    if mode == "scripted":
        env["PYTHON_DOTENV_DISABLED"] = "1"
        env["GEMINI_MODEL"] = "evaluation-scripted"
        for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS",
                     "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
            env.pop(name, None)
    return env


def install_worker_guard(root: Path, mode, stack: ExitStack):
    """Install a process-lifetime audit hook in a disposable worker only."""
    root = root.resolve()
    scope = local()
    violations = []

    def reject(reason):
        violations.append(reason)
        raise IsolationError(reason)

    def require_local(target):
        if isinstance(target, int):
            return
        path = os.fsdecode(target)
        if path != os.devnull and not Path(path).resolve().is_relative_to(root):
            reject("Filesystem write outside evaluation storage was blocked")

    def audit(event, args):
        if event == "sqlite3.connect":
            target = os.fsdecode(args[0])
            if target != ":memory:" and not Path(target).resolve().is_relative_to(root):
                reject("SQLite access outside evaluation storage was blocked")
        elif event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            require_local(args[0])
        elif event in {"os.mkdir", "os.remove", "os.rmdir", "os.chmod"}:
            require_local(args[0])
        elif event == "os.rename":
            require_local(args[0])
            require_local(args[1])
        elif event in {"socket.bind", "socket.connect", "socket.getaddrinfo", "socket.sendto",
                       "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo"}:
            if getattr(scope, "socketpair", False) and event in {"socket.bind", "socket.connect"}:
                if isinstance(args[1], tuple) and args[1][0] in {"127.0.0.1", "::1"}:
                    return
            if getattr(scope, "model_request", False):
                if event == "socket.connect" and isinstance(args[1], tuple) and args[1][1] == 443:
                    return
                if event == "socket.getaddrinfo" and args[0] in {MODEL_HOST, MODEL_HOST.encode()}:
                    return
            reject("Unexpected network access was blocked")

    original_pair = socket.socketpair

    def socketpair(*args, **kwargs):
        # Windows implements asyncio's private wakeup socketpair over loopback.
        scope.socketpair = True
        try:
            return original_pair(*args, **kwargs)
        finally:
            scope.socketpair = False

    stack.enter_context(patch.object(socket, "socketpair", socketpair))

    if mode == "live":
        import httpx

        def live_send(send):
            def guarded(client, request):
                url = request.url
                if url.scheme != "https" or url.host != MODEL_HOST or url.port not in {None, 443} or url.userinfo:
                    reject("Only the direct Gemini API endpoint is allowed")
                scope.model_request = True
                try:
                    return send(client, request)
                finally:
                    scope.model_request = False
            return guarded

        clients = [httpx.Client]
        try:
            import httpx2
        except ImportError:
            pass
        else:
            clients.append(httpx2.Client)
        for client in clients:
            stack.enter_context(patch.object(client, "_send_single_request", live_send(client._send_single_request)))

    sys.addaudithook(audit)
    return violations


class Sandbox:
    def _start(self, register):
        from fastapi.testclient import TestClient
        from api.main import create_app

        self.app = create_app(
            data_dir=self.root, model_factory=self.model_factory, frontend_origin=ORIGIN, api_origin=ORIGIN,
        )
        self.auth_db = self.app.state.auth_db_path
        self.clients = {}

        def make_client():
            return TestClient(
                self.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, raise_server_exceptions=False,
            )

        self.app_stack.enter_context(make_client())
        users = {}
        for alias in self.state.users if self.state else ("owner",):
            client = make_client()
            self.app_stack.callback(client.close)
            credentials = {"email": f"{alias}@example.com", "password": "evaluation-fixture-only"}
            if register and client.post("/auth/register", json=credentials).status_code != 201:
                raise IsolationError("Synthetic account registration failed")
            session = client.post("/auth/login", json=credentials)
            if session.status_code != 200:
                raise IsolationError("Synthetic account sign-in failed")
            users[alias] = session.json()["id"]
            self.clients[alias] = client
        return users

    def restart(self):
        self.app_stack.close()
        users = self._start(register=False)
        if users != {alias: item.user_id for alias, item in self.storage.items()}:
            raise IsolationError("Synthetic account identity did not survive restart")

    def __init__(self, root, scenario, model_factory, stack):
        from database import get_connection, init_db
        from job_inventory import JobInventory
        from monitoring_store import MonitoringStore
        from thread_store import create_thread
        from user_data_store import save_user_preferences, save_user_profile
        from user_storage import get_storage_for_user

        self.root = root
        self.model_factory = model_factory
        self.state = scenario.initial_state
        self.app_stack = stack.enter_context(ExitStack())
        self.storage = {}
        self.threads = {}
        self.owners = self.state.threads if self.state else {"conversation": "owner"}

        for alias, user_id in self._start(register=True).items():
            storage = get_storage_for_user(user_id, self.app.state.user_data_root)
            self.storage[alias] = storage
            init_db(storage.applications_db)
            JobInventory(storage.inventory_db)
            MonitoringStore(storage.monitoring_db)
            if scenario.candidate is not None:
                save_user_profile(user_id, scenario.candidate.profile, db_path=self.auth_db)
            if scenario.input.criteria is not None:
                save_user_preferences(user_id, scenario.input.criteria, db_path=self.auth_db)
            if scenario.search_response and scenario.search_response.prior_inventory:
                JobInventory(storage.inventory_db).record_discovery([
                    scenario.jobs[key].listing for key in scenario.search_response.prior_inventory
                ], complete_source_ids=[])

        for thread, owner in self.owners.items():
            self.threads[thread] = create_thread(self.storage[owner].user_id, db_path=self.auth_db)
        if self.state:
            for seed in self.state.applications.values():
                record = seed.record
                with get_connection(self.storage[seed.owner].applications_db) as conn:
                    conn.execute(
                        "INSERT INTO applications"
                        " (id, company, role, application_link, status, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (record.id, record.company, record.role, record.application_link,
                         record.status, record.created_at, record.updated_at),
                    )
