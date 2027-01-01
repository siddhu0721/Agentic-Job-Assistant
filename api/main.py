from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from filelock import Timeout
from langsmith import tracing_context
from starlette.datastructures import Headers, MutableHeaders

from alert_store import AlertStore
from api.agent_service import AgentService
from api.auth_routes import AUTH_ATTEMPT_PATHS, AUTH_BODY_LIMIT, require_trusted_origin, router as auth_router
from api.dependencies import UserStorageDep
from api.profile_routes import MAX_PDF_BYTES, router as profile_router
from api.schemas import AlertItem, ApprovalRequest, ChatRequest, ChatResponse, SearchRequest, SearchResponse
from api.streaming import create_stream_response
from api.watch_routes import router as watch_router
from auth_store import init_auth_store
from auth_rate_limit import AuthRateLimiter
from database import init_db, list_applications
from discovery_pipeline import search_jobs
from job_cache import JobCache
from job_inventory import JobInventory
from ranking import rank_analyzed_jobs
from schemas import ApplicationRecord, InventoryRecord, JobSearchCriteria
from settings import AUTH_DB_PATH, USER_DATA_ROOT, AuthSettings
from source_registry import get_job_sources
from thread_store import init_thread_store
from user_data_store import get_user_preferences, get_user_profile, init_user_data_store
from observability import (
    Operation,
    OperationKind,
    Stage,
)
from ops_monitoring.sink import writer_lifespan


InventoryStatus = Literal["observed", "missing", "unavailable"]
TrustedOrigin = Annotated[None, Depends(require_trusted_origin)]
SSE_RESPONSE = {
    200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}
}


class PrivateResponses:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        with tracing_context(enabled=False):
            return await self._respond(scope, receive, send)

    async def _respond(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_private(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("Cache-Control", "no-store")
                headers.setdefault("X-Content-Type-Options", "nosniff")
            await send(message)

        path = scope["path"]
        root = scope.get("root_path", "").rstrip("/")
        if root and path.startswith(root + "/"):
            path = path[len(root):]

        if scope["method"] == "POST" and path.rstrip("/") in AUTH_ATTEMPT_PATHS:
            return await self._bounded_auth_body(scope, receive, send_private)

        if scope["method"] == "POST" and path == "/profile/parse-resume":
            # Allow multipart framing in addition to the exact file limit in the route.
            limit = MAX_PDF_BYTES + 64 * 1024
            length = Headers(scope=scope).get("content-length")
            if length and length.isdecimal() and int(length) > limit:
                response = JSONResponse({"detail": "Resume must be at most 5 MB"}, status_code=413)
                return await response(scope, receive, send_private)

            total = 0

            async def receive_limited():
                nonlocal total
                message = await receive()
                total += len(message.get("body", b""))
                if total > limit:
                    raise HTTPException(status_code=413, detail="Resume must be at most 5 MB")
                return message

            return await self.app(scope, receive_limited, send_private)

        return await self.app(scope, receive, send_private)

    async def _bounded_auth_body(self, scope, receive, send):
        too_large = JSONResponse({"detail": "Authentication request is too large."}, status_code=413)
        length = Headers(scope=scope).get("content-length")
        if length and length.isascii() and length.isdecimal():
            length = length.lstrip("0") or "0"
            if len(length) > len(str(AUTH_BODY_LIMIT)) or int(length) > AUTH_BODY_LIMIT:
                return await too_large(scope, receive, send)

        body = bytearray()
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > AUTH_BODY_LIMIT:
                return await too_large(scope, receive, send)
            body.extend(chunk)
            more_body = message.get("more_body", False)

        async def replay():
            nonlocal body
            if body is None:
                return await receive()
            request = {"type": "http.request", "body": bytes(body), "more_body": False}
            body = None
            return request

        return await self.app(scope, replay, send)


def create_app(
    data_dir: str | Path | None = None,
    *,
    model_factory=None,
    frontend_origin: str | None = None,
    api_origin: str | None = None,
    cookie_secure: bool | None = None,
    telemetry_dir: str | Path | None = None,
    uses_socket_peer: bool = False,
) -> FastAPI:
    auth_settings = AuthSettings.from_env(
        frontend_origin=frontend_origin, api_origin=api_origin, cookie_secure=cookie_secure,
    )
    use_process_telemetry = data_dir is None
    if data_dir is None:
        auth_db_path = AUTH_DB_PATH
        user_data_root = USER_DATA_ROOT
    else:
        data_dir = Path(data_dir).resolve()
        auth_db_path = data_dir / "auth.sqlite3"
        user_data_root = data_dir / "users"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if auth_settings.trusted_proxy_ips and not uses_socket_peer:
            raise RuntimeError("AUTH_TRUSTED_PROXY_IPS requires the python -m api.server launcher")
        init_auth_store(auth_db_path)
        app.state.auth_rate_limiter = AuthRateLimiter(
            auth_db_path, secret=auth_settings.rate_limit_secret, max_buckets=auth_settings.max_buckets,
        )
        init_user_data_store(auth_db_path)
        init_thread_store(auth_db_path)

        with (
            writer_lifespan("api", telemetry_dir, use_environment=use_process_telemetry),
            ThreadPoolExecutor(max_workers=4, thread_name_prefix="chat-stream") as executor,
        ):
            app.state.stream_executor = executor
            app.state.agent_service = AgentService(model_factory, auth_db_path=auth_db_path)
            yield

    app = FastAPI(
        title="Agentic Job Search API", version="1.0.0", lifespan=lifespan,
        docs_url="/docs" if auth_settings.docs_enabled else None,
        redoc_url="/redoc" if auth_settings.docs_enabled else None,
        openapi_url="/openapi.json" if auth_settings.docs_enabled else None,
    )
    app.state.auth_db_path = auth_db_path
    app.state.user_data_root = user_data_root
    app.state.auth_settings = auth_settings
    app.state.cookie_secure = auth_settings.cookie_secure
    app.state.trusted_origins = {auth_settings.frontend_origin, auth_settings.api_origin}

    app.add_middleware(PrivateResponses)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[auth_settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Accept", "X-Expected-User"],
        expose_headers=["Retry-After"],
    )

    app.include_router(auth_router)
    app.include_router(profile_router)
    app.include_router(watch_router)

    @app.exception_handler(RequestValidationError)
    async def bad_input(_request, error):
        # Validation inputs may include credentials, resumes or chat messages.
        errors = [
            {key: item[key] for key in ("loc", "type", "msg")}
            for item in error.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/applications", response_model=list[ApplicationRecord])
    def get_applications(storage: UserStorageDep):
        init_db(db_path=storage.applications_db)
        return list_applications(db_path=storage.applications_db)

    @app.get("/alerts", response_model=list[AlertItem])
    def get_alerts(storage: UserStorageDep):
        return AlertStore(storage.monitoring_db).list_unread()

    @app.patch("/alerts/{alert_id}/read", status_code=204)
    def mark_alert_as_read(alert_id: int, storage: UserStorageDep, _origin: TrustedOrigin):
        if not AlertStore(storage.monitoring_db).mark_read(alert_id):
            raise HTTPException(status_code=404, detail="Alert not found")
        return Response(status_code=204)

    @app.get("/jobs", response_model=list[InventoryRecord])
    def get_jobs(storage: UserStorageDep, status: InventoryStatus | None = None):
        return JobInventory(storage.inventory_db).list_inventory(status=status)

    @app.post("/jobs/search", response_model=SearchResponse)
    def execute_search(request: SearchRequest, storage: UserStorageDep, _origin: TrustedOrigin):
        candidate = get_user_profile(storage.user_id, db_path=auth_db_path)
        if candidate is None:
            raise HTTPException(status_code=409, detail="Please configure your candidate profile first")

        criteria = request.criteria
        if criteria is None:
            criteria = (
                get_user_preferences(storage.user_id, db_path=auth_db_path)
                or JobSearchCriteria()
            )

        try:
            result = search_jobs(
                sources=get_job_sources(),
                candidate=candidate,
                criteria=criteria,
                max_analyses=request.max_analyses,
                inventory=JobInventory(storage.inventory_db),
                cache=JobCache(storage.analysis_cache_db),
            )
        except Timeout as error:
            raise HTTPException(status_code=503, detail="Another discovery run is in progress") from error

        analysis = result.analysis
        ranked = rank_analyzed_jobs(analysis.analyzed, candidate, criteria)
        return SearchResponse(
            discovered_count=len(result.discovery.jobs),
            filtered_count=len(result.filtering.jobs),
            analyzed_count=len(analysis.analyzed),
            failed_sources=list(result.discovery.failed_sources),
            failed_analysis_count=len(analysis.failed),
            skipped_count=len(analysis.skipped),
            deferred_count=len(analysis.deferred),
            cache_hits=analysis.cache_hits,
            fresh_extractions=analysis.fresh_extractions,
            jobs=ranked[:request.max_results],
        )

    @app.post("/chat", response_model=ChatResponse)
    def chat(request: ChatRequest, storage: UserStorageDep, _origin: TrustedOrigin):
        return app.state.agent_service.chat(request, storage=storage)

    @app.get("/chat/{thread_id}/history", response_model=ChatResponse)
    def get_history(thread_id: UUID, storage: UserStorageDep):
        return app.state.agent_service.history(thread_id, storage=storage)

    @app.post(
        "/chat/stream",
        response_class=StreamingResponse,
        responses=SSE_RESPONSE
    )
    def chat_stream(
        request: ChatRequest,
        storage: UserStorageDep,
        _origin: TrustedOrigin
    ):

        trace_operation = Operation(OperationKind.CHAT)
        trace_operation.mark(Stage.ACCEPTED)

        return create_stream_response(
            app.state.stream_executor,

            lambda emit: app.state.agent_service.chat(
                request,
                storage=storage,
                emit=emit,
                operation=trace_operation
            ),

            trace_operation=trace_operation
        )

    @app.post("/chat/{thread_id}/approve", response_model=ChatResponse)
    def approve_chat(
        thread_id: UUID, request: ApprovalRequest, storage: UserStorageDep,
        _origin: TrustedOrigin,
    ):
        return app.state.agent_service.approve(thread_id, request, storage=storage)

    @app.post(
        "/chat/{thread_id}/approve/stream",
        response_class=StreamingResponse,
        responses=SSE_RESPONSE,
    )
    def approve_stream(
        thread_id: UUID, request: ApprovalRequest, storage: UserStorageDep,
        _origin: TrustedOrigin,
    ):
        trace_operation = Operation(OperationKind.APPROVAL)
        trace_operation.mark(Stage.ACCEPTED)

        return create_stream_response(
            app.state.stream_executor,
            lambda emit: app.state.agent_service.approve(
                thread_id, request, storage=storage, emit=emit, operation=trace_operation,
            ),
            trace_operation=trace_operation,
        )

    return app


app = create_app()
