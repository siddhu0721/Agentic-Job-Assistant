import os

from pathlib import Path
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI

from job_inventory import JobInventory
from alert_store import AlertStore
from database import init_db

from typing import Literal
from schemas import InventoryRecord
from database import list_applications
from schemas import ApplicationRecord
from fastapi import HTTPException, Response
from api.schemas import (
    SearchRequest,
    SearchResponse
)

from filelock import Timeout

from uuid import UUID

from api.agent_service import AgentService

from api.schemas import (
    ChatRequest,
    ChatResponse,
    ApprovalRequest
)

from concurrent.futures import ThreadPoolExecutor

from api.streaming import create_stream_response

from fastapi.middleware.cors import CORSMiddleware
from api.schemas import AlertItem
from api.profile_routes import router as profile_router
from api.auth_routes import router as auth_router

from auth_store import init_auth_store
from user_data_store import init_user_data_store
from api.dependencies import UserStorageDep
from user_data_store import get_user_profile
from fastapi import Depends

from source_registry import get_job_sources
from discovery_pipeline import search_jobs
from ranking import rank_analyzed_jobs
from api.auth_routes import require_trusted_origin
from thread_store import init_thread_store
from api.dependencies import get_current_user
from schemas import UserPublic

load_dotenv()

def create_app(
    data_dir: str | Path = "data",
    profile_path: str | Path | None = None
) -> FastAPI:

    data_dir = Path(data_dir)

    profile_path = Path(
        profile_path
        or os.getenv(
            "JOB_PROFILE_PATH",
            "data/demo_profile.json"
        )
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):

        data_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        app.state.inventory = JobInventory(
            data_dir / "job_inventory.db"
        )

        app.state.alert_store = AlertStore(
            data_dir / "alerts.db"
        )

        app.state.applications_db = (
            data_dir / "applications.db"
        )

        init_db(
            db_path=app.state.applications_db
        )

        init_auth_store()

        init_user_data_store()

        init_thread_store()

        app.state.profile_path = profile_path

        with ThreadPoolExecutor(
            max_workers=1
        ) as executor:

            app.state.stream_executor = executor

            app.state.agent_service = AgentService()

            yield

    app = FastAPI(
        title="Agentic Job Search API",
        version="1.0.0",
        lifespan=lifespan
    )

    app.include_router(auth_router)

    app.include_router(profile_router)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:3000"
        ],
        allow_credentials=True,
        allow_methods=[
            "GET",
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
            "OPTIONS"
        ],
        allow_headers=[
            "Content-Type",
            "Accept"
        ],
    )

    @app.get("/health")
    def health():

        return {
            "status": "ok"
        }

    @app.get(
        "/applications",
        response_model=list[ApplicationRecord]
    )
    def get_applications(
        storage: UserStorageDep
    ):

        application_store = ApplicationStore(
            db_path=storage.applications_db
        )

        return application_store.list_applications()

    @app.get(
        "/alerts",
        response_model=list[AlertItem]
    )
    def get_alerts(
        storage: UserStorageDep
    ):

        monitoring_store = MonitoringStore(
            db_path=storage.monitoring_db
        )

        return monitoring_store.list_unread_alerts()

    @app.patch(
        "/alerts/{alert_id}/read",
        status_code=204,
        dependencies=[Depends(require_trusted_origin)]
    )
    def mark_alert_as_read(
        alert_id: int,
        storage: UserStorageDep
    ):

        monitoring_store = MonitoringStore(
            db_path=storage.monitoring_db
        )

        updated = monitoring_store.mark_read(alert_id)

        if not updated:

            raise HTTPException(
                status_code=404,
                detail="Alert not found"
            )

        return Response(status_code=204)


    @app.post(
        "/jobs/search",
        response_model=SearchResponse,
        dependencies=[Depends(require_trusted_origin)]
    )
    def execute_search(
        request: SearchRequest,
        storage: UserStorageDep
    ):

        # Load user-specific candidate profile
        candidate = get_user_profile(storage.user_id)

        if candidate is None:
            raise HTTPException(
                status_code=409,
                detail="Please configure your candidate profile first"
            )

        # Initialize user-specific job inventory
        inventory = JobInventory(
            db_path=storage.inventory_db
        )

        try:

            result = search_jobs(
                sources=get_job_sources(),
                candidate=candidate,
                criteria=request.criteria,
                max_analyses=request.max_analyses,
                inventory=inventory
            )

        except Timeout as e:

            raise HTTPException(
                status_code=503,
                detail="Another discovery run is in progress"
            ) from e

        ranked = rank_analyzed_jobs(
            jobs=result.analysis.analyzed,
            candidate=candidate,
            criteria=request.criteria
        )

        return SearchResponse(
            discovered_count=len(
                result.discovery.jobs
            ),

            analyzed_count=len(
                result.analysis.analyzed
            ),

            failed_sources=list(
                result.discovery.failed_sources
            ),

            failed_analysis_count=len(
                result.analysis.failed
            ),

            deferred_count=len(
                result.analysis.deferred
            ),

            cache_hits=result.analysis.cache_hits,

            jobs=ranked[:request.max_results]
        )

    @app.get(
        "/jobs",
        response_model=list[InventoryRecord]
    )
    def get_jobs(
        storage: UserStorageDep,
        status: str | None = None
    ):

        inventory = JobInventory(
            db_path=storage.inventory_db
        )

        return inventory.list_inventory(
            status=status
        )

    @app.post(
        "/chat",
        response_model=ChatResponse,
        dependencies=[Depends(require_trusted_origin)]
    )
    def chat(
        request: ChatRequest,
        current_user: UserPublic = Depends(get_current_user)
    ):

        return app.state.agent_service.chat(
            request,
            current_user=current_user
        )


    @app.get(
        "/chat/{thread_id}/history",
        response_model=ChatResponse
    )
    def get_history(
        thread_id: UUID,
        current_user: UserPublic = Depends(get_current_user)
    ):

        return app.state.agent_service.history(
            thread_id,
            current_user=current_user
        )


    @app.post(
        "/chat/stream",
        dependencies=[Depends(require_trusted_origin)]
    )
    def chat_stream(
        request: ChatRequest,
        current_user: UserPublic = Depends(get_current_user)
    ):

        return create_stream_response(

            executor=app.state.stream_executor,

            operation=lambda emit: (
                app.state.agent_service.chat(
                    request,
                    current_user=current_user,
                    emit=emit
                )
            )
        )


    @app.post(
        "/chat/{thread_id}/approve/stream",
        dependencies=[Depends(require_trusted_origin)]
    )
    def approve_stream(
        thread_id: UUID,
        request: ApprovalRequest,
        current_user: UserPublic = Depends(get_current_user)
    ):

        return create_stream_response(

            executor=app.state.stream_executor,

            operation=lambda emit: (
                app.state.agent_service.approve(
                    thread_id,
                    request,
                    current_user=current_user,
                    emit=emit
                )
            )
        )


    @app.post(
        "/chat/{thread_id}/approve",
        response_model=ChatResponse,
        dependencies=[Depends(require_trusted_origin)]
    )
    def approve_chat(
        thread_id: UUID,
        request: ApprovalRequest,
        current_user: UserPublic = Depends(get_current_user)
    ):

        return app.state.agent_service.approve(
            thread_id,
            request,
            current_user=current_user
        )

    return app

app = create_app()
