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
import sqlite3

from contextlib import closing
from uuid import UUID

from langgraph.checkpoint.sqlite import SqliteSaver

from api.agent_service import AgentService

from api.schemas import (
    ChatRequest,
    ChatResponse,
    ApprovalRequest
)

from concurrent.futures import ThreadPoolExecutor

from api.streaming import create_stream_response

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

        app.state.profile_path = profile_path

        with closing(
            sqlite3.connect(
                data_dir / "api_checkpoints.db",
                check_same_thread=False,
                timeout=30
            )
        ) as conn, ThreadPoolExecutor(
            max_workers=1
        ) as executor:

            app.state.stream_executor = executor

            checkpointer = SqliteSaver(conn)

            def graph_factory():

                from llm import model
                from tools import create_tools
                from graph_agent import build_graph

                tools = create_tools(
                    db_path=app.state.applications_db,

                    profile_path=str(
                        app.state.profile_path
                    )
                )

                model_with_tools = model.bind_tools(tools)

                return build_graph(
                    model_with_tools=model_with_tools,
                    tools=tools,
                    checkpointer=checkpointer
                )

            app.state.agent_service = AgentService(
                graph_factory
            )

            yield

    app = FastAPI(
        title="Agentic Job Search API",
        version="1.0.0",
        lifespan=lifespan
    )

    @app.get("/health")
    def health():

        return {
            "status": "ok"
        }

    @app.get(
        "/jobs",
        response_model=list[InventoryRecord]
    )

    @app.get(
        "/applications",
        response_model=list[ApplicationRecord]
    )

    def get_applications():

        return list_applications(
            db_path=app.state.applications_db
        )

    @app.get("/alerts")
    def get_alerts():

        return app.state.alert_store.list_unread()

    @app.patch(
        "/alerts/{alert_id}/read",
        status_code=204
    )
    def mark_alert_read(alert_id: int):

        updated = app.state.alert_store.mark_read(
            alert_id
        )

        if not updated:

            raise HTTPException(
                status_code=404,
                detail="Alert not found"
            )

        return Response(status_code=204)

    @app.post(
        "/jobs/search",
        response_model=SearchResponse
    )
    def execute_search(
        request: SearchRequest
    ):

        if not app.state.profile_path.is_file():

            raise HTTPException(
                status_code=503,
                detail="Candidate profile is not configured"
            )

        from profile_store import load_profile
        from source_registry import get_job_sources
        from discovery_pipeline import search_jobs
        from ranking import rank_analyzed_jobs

        candidate = load_profile(
            app.state.profile_path
        )

        try:

            result = search_jobs(
                sources=get_job_sources(),
                candidate=candidate,
                criteria=request.criteria,
                max_analyses=request.max_analyses,
                inventory=app.state.inventory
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

    def list_jobs(
        status: Literal[
            "observed",
            "missing",
            "unavailable"
        ] | None = None
    ):

        return app.state.inventory.list_inventory(
            status=status
        )

    @app.post(
        "/chat",
        response_model=ChatResponse
    )
    def chat(request: ChatRequest):

        return app.state.agent_service.chat(
            request
        )


    @app.get(
        "/chat/{thread_id}/history",
        response_model=ChatResponse
    )
    def chat_history(thread_id: UUID):

        return app.state.agent_service.history(
            thread_id
        )

    @app.post("/chat/stream")
    def chat_stream(request: ChatRequest):

        return create_stream_response(

            executor=app.state.stream_executor,

            operation=lambda emit: (
                app.state.agent_service.chat(
                    request,
                    emit=emit
                )
            )
        )

    @app.post("/chat/{thread_id}/approve/stream")
    def approve_stream(
        thread_id: UUID,
        request: ApprovalRequest
    ):

        return create_stream_response(

            executor=app.state.stream_executor,

            operation=lambda emit: (
                app.state.agent_service.approve(
                    thread_id,
                    request,
                    emit=emit
                )
            )
        )

    @app.post(
        "/chat/{thread_id}/approve",
        response_model=ChatResponse
    )
    def approve_chat(
        thread_id: UUID,
        request: ApprovalRequest
    ):

        return app.state.agent_service.approve(
            thread_id,
            request
        )

    return app

app = create_app()