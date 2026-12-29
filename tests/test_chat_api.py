import json
from uuid import uuid4

import pytest

from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.main import create_app

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from api.agent_service import AgentService, validate_approval
from graph_agent import build_graph

from api.schemas import (
    PendingApproval,
    PendingToolCall,
    ApprovalRequest
)


class FakeChatModel:
    def invoke(self, messages):
        latest = messages[-1]
        if isinstance(latest, ToolMessage):
            return AIMessage(content=latest.content)
        if latest.content == "Track this job":
            return AIMessage(content="", tool_calls=[{
                "name": "track_job",
                "args": {"company": "Example"},
                "id": "track-1"
            }])
        return AIMessage(content=f"Received {latest.content}")


@pytest.fixture
def chat_client(tmp_path):
    @tool
    def track_job(company: str, operation_id: str) -> dict:
        """Save the job to the tracker."""
        return {"company": company, "saved": True}

    app = create_app(data_dir=tmp_path)
    with TestClient(app) as client:
        app.state.agent_service = AgentService(lambda: build_graph(
            FakeChatModel(), [track_job], checkpointer=InMemorySaver()
        ))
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
        "error", {"status_code": 404, "detail": "Conversation not found"}
    )]
    assert chat_client.get(f"/chat/{thread_id}/history").status_code == 404


@pytest.mark.parametrize("stream", [True, False])
def test_chat_approval_resumes_the_checkpoint(chat_client, stream):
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
    assert json.loads(state["messages"][-1]["content"]) == {
        "success": True, "data": {"company": "Example", "saved": True}
    }
    assert chat_client.get(f"/chat/{thread_id}/history").json() == state


def test_empty_message(tmp_path):

    app = create_app(data_dir=tmp_path)

    with TestClient(app) as client:

        response = client.post(
            "/chat",
            json={"message": "   "}
        )

        assert response.status_code == 422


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
