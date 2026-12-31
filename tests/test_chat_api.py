import json
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest

from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.main import create_app

from langchain_core.messages import AIMessage, ToolMessage
from api.agent_service import validate_approval
from conftest import sign_in
from settings import FRONTEND_ORIGIN

from api.schemas import (
    PendingApproval,
    PendingToolCall,
    ApprovalRequest
)


class FakeChatModel:
    def bind_tools(self, tools):
        assert {"track_job", "search_job_opportunities"} <= {tool.name for tool in tools}
        return self

    def invoke(self, messages):
        latest = messages[-1]
        if isinstance(latest, ToolMessage):
            return AIMessage(content=latest.content)
        if latest.content == "Track this job":
            return AIMessage(content="", tool_calls=[{
                "name": "track_job",
                "args": {"company": "Example", "role": "Engineer"},
                "id": "track-1"
            }])
        return AIMessage(content=f"Received {latest.content}")


@pytest.fixture
def chat_client(tmp_path):
    app = create_app(data_dir=tmp_path, model_factory=FakeChatModel)
    with TestClient(app, base_url="https://testserver", headers={"Origin": FRONTEND_ORIGIN}) as client:
        sign_in(client, "candidate@example.com")
        yield client


def read_events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for frame in response.text.split("\n\n"):
        if frame.startswith("event: "):
            event, data = frame.splitlines()
            events.append((
                event.removeprefix("event: "),
                json.loads(data.removeprefix("data: "))
            ))
    return events


def test_streamed_chat_uses_same_thread_for_history_and_follow_up(chat_client):
    response = chat_client.post("/chat/stream", json={"message": "Hello"})
    events = read_events(response)
    assert [event for event, _ in events] == [
        "started", "progress", "progress", "state"
    ]
    thread_id = events[0][1]["thread_id"]
    assert events[-1][1]["thread_id"] == thread_id
    history = chat_client.get(f"/chat/{thread_id}/history")
    assert history.status_code == 200
    assert history.json() == events[-1][1]

    response = chat_client.post("/chat", json={
        "thread_id": thread_id, "message": "Follow up"
    })
    assert response.status_code == 200
    assert [message["content"] for message in response.json()["messages"]] == [
        "Hello", "Received Hello", "Follow up", "Received Follow up"
    ]


def test_streamed_chat_rejects_an_unknown_thread(chat_client):
    thread_id = str(uuid4())
    response = chat_client.post("/chat/stream", json={
        "thread_id": thread_id, "message": "Hello"
    })
    assert read_events(response) == [(
        "error", {"status_code": 404, "detail": "Thread not found"}
    )]
    assert chat_client.get(f"/chat/{thread_id}/history").status_code == 404


@pytest.mark.parametrize("stream", [True, False])
def test_chat_approval_resumes_the_checkpoint(chat_client, stream, caplog):
    caplog.set_level(logging.INFO, logger="job_agent.telemetry")
    response = chat_client.post("/chat/stream", json={"message": "Track this job"})
    pending = read_events(response)[-1][1]
    assert pending["status"] == "awaiting_approval"
    thread_id = pending["thread_id"]
    assert chat_client.get(f"/chat/{thread_id}/history").json() == pending

    url = f"/chat/{thread_id}/approve"
    if stream:
        url += "/stream"
    approval = pending["approval"]
    response = chat_client.post(url, json={
        "interrupt_id": approval["interrupt_id"],
        "checkpoint_id": approval["checkpoint_id"],
        "decisions": {"track-1": True}
    })
    assert response.status_code == 200
    if stream:
        events = read_events(response)
        assert events[-1][0] == "state"
        state = events[-1][1]
    else:
        state = response.json()
    assert state["status"] == "ready"
    assert state["approval"] is None
    applications = chat_client.get("/applications").json()
    assert len(applications) == 1
    assert applications[0]["company"] == "Example"
    assert json.loads(state["messages"][-1]["content"]) == {
        "success": True, "data": applications[0]
    }
    assert chat_client.get(f"/chat/{thread_id}/history").json() == state

    telemetry = [
        json.loads(record.getMessage()) for record in caplog.records
        if record.name == "job_agent.telemetry"
    ]
    graph_stages = [
        "accepted", "worker_started", "graph_started", "graph_returned", "final_state_ready",
    ]
    stream_stages = [*graph_stages, "state_yielded", "stream_finalized"]
    chat = [entry for entry in telemetry if entry["operation"] == "chat"]
    approval = [entry for entry in telemetry if entry["operation"] == "approval"]
    assert [entry["stage"] for entry in chat] == stream_stages
    assert [entry["stage"] for entry in approval] == (stream_stages if stream else graph_stages)
    chat_ids = {entry["operation_id"] for entry in chat}
    approval_ids = {entry["operation_id"] for entry in approval}
    assert len(chat_ids) == len(approval_ids) == 1
    assert chat_ids.isdisjoint(approval_ids)


def test_empty_message(chat_client):
    response = chat_client.post("/chat", json={"message": "   "})
    assert response.status_code == 422


def test_pending_approval_survives_restart_and_only_owner_can_resume(tmp_path):
    headers = {"Origin": FRONTEND_ORIGIN}
    kwargs = {"base_url": "https://testserver", "headers": headers}
    email = "owner@example.com"
    with TestClient(create_app(tmp_path, model_factory=FakeChatModel), **kwargs) as owner:
        sign_in(owner, email)
        pending = owner.post("/chat", json={"message": "Track this job"}).json()
        assert pending["status"] == "awaiting_approval"
        assert owner.get("/applications").json() == []

    app = create_app(tmp_path, model_factory=FakeChatModel)
    with TestClient(app, **kwargs) as owner, TestClient(app, **kwargs) as other:
        sign_in(owner, email, register=False)
        sign_in(other, "other@example.com")
        thread = pending["thread_id"]
        approval = pending["approval"]
        request = {
            "interrupt_id": approval["interrupt_id"],
            "checkpoint_id": approval["checkpoint_id"],
            "decisions": {"track-1": True},
        }
        url = f"/chat/{thread}/approve"
        assert owner.get(f"/chat/{thread}/history").json() == pending
        assert other.get(f"/chat/{thread}/history").status_code == 404
        assert other.post("/chat", json={"thread_id": thread, "message": "Hello"}).status_code == 404
        assert read_events(other.post("/chat/stream", json={
            "thread_id": thread, "message": "Hello"
        }))[-1][1]["status_code"] == 404
        assert other.post(url, json=request).status_code == 404
        assert read_events(other.post(url + "/stream", json=request))[-1][1]["status_code"] == 404
        assert owner.post(url, json={**request, "checkpoint_id": "stale"}).status_code == 409
        assert owner.post(url, json={**request, "decisions": {"track-1": "true"}}).status_code == 422
        assert owner.get("/applications").json() == []
        assert owner.post(url, json=request).status_code == 200
        assert owner.post(url, json=request).status_code == 409
        assert len(owner.get("/applications").json()) == 1
        assert other.get("/applications").json() == []


def test_declined_api_approval_leaves_tracker_unchanged(chat_client):
    pending = chat_client.post("/chat", json={"message": "Track this job"}).json()
    approval = pending["approval"]
    result = chat_client.post(f"/chat/{pending['thread_id']}/approve", json={
        "interrupt_id": approval["interrupt_id"],
        "checkpoint_id": approval["checkpoint_id"],
        "decisions": {"track-1": False},
    })
    assert result.status_code == 200 and result.json()["status"] == "ready"
    assert json.loads(result.json()["messages"][-1]["content"])["success"] is False
    assert chat_client.get("/applications").json() == []


def test_busy_thread_does_not_block_unrelated_threads(tmp_path):
    entered = Event()
    release = Event()

    class BlockingModel(FakeChatModel):
        def invoke(self, messages):
            if messages[-1].content == "Block":
                entered.set()
                if not release.wait(12):
                    raise RuntimeError("Test did not release the model")
            return super().invoke(messages)

    app = create_app(tmp_path, model_factory=BlockingModel)
    with TestClient(app, base_url="https://testserver", headers={"Origin": FRONTEND_ORIGIN}) as client:
        sign_in(client, "owner@example.com")
        thread = client.post("/chat", json={"message": "Hello"}).json()["thread_id"]

        with ThreadPoolExecutor(max_workers=1) as executor:
            running = executor.submit(client.post, "/chat/stream", json={
                "thread_id": thread, "message": "Block"
            })
            try:
                assert entered.wait(4)
                assert client.get(f"/chat/{thread}/history").status_code == 409
                conflict = client.post("/chat", json={"thread_id": thread, "message": "Duplicate"})
                assert conflict.status_code == 409
                other = client.post("/chat/stream", json={"message": "Unrelated"})
                assert read_events(other)[-1][1]["status"] == "ready"
            finally:
                release.set()
            assert read_events(running.result(timeout=4))[-1][1]["status"] == "ready"


def test_stale_approval():

    pending = PendingApproval(
        interrupt_id="interrupt1",
        checkpoint_id="checkpoint1",
        calls=[
            PendingToolCall(
                id="call1",
                name="track_job",
                args={}
            )
        ]
    )

    request = ApprovalRequest(
        interrupt_id="interrupt1",
        checkpoint_id="old_checkpoint",
        decisions={"call1": True}
    )

    with pytest.raises(HTTPException) as exc:

        validate_approval(
            pending,
            request
        )

    assert exc.value.status_code == 409
