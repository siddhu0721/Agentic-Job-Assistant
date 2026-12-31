from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
import graph_agent
from database import list_applications

from observability import Operation, OperationKind
from tools import create_tools


class FakeModel:

    def __init__(self, responses):

        self.responses = iter(responses)

    def invoke(self, messages):

        return next(self.responses)


from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from graph_agent import (
    build_graph,
    run_turn,
    make_config,
    resume_approval
)


@pytest.mark.parametrize("stream", [False, True])
def test_graph_execution_preserves_checkpoint_and_trace_config(stream):
    graph = Mock()
    config = make_config("trace-test-thread")
    config["tags"] = ["existing-tag"]
    config["metadata"] = {"existing_key": "existing-value"}
    context = object()
    operation = Operation(OperationKind.CHAT)

    result = graph_agent.execute_graph(
        graph, {}, config, context=context, operation=operation, stream=stream,
    )

    method = graph.stream if stream else graph.invoke
    method.assert_called_once()
    assert result is method.return_value
    trace_config = method.call_args.kwargs["config"]
    assert trace_config["configurable"] == {"thread_id": "trace-test-thread"}
    assert trace_config["recursion_limit"] == config["recursion_limit"]
    assert trace_config["run_name"] == "job-agent.chat"
    assert trace_config["tags"] == ["existing-tag", "job-search-agent", "chat"]
    assert trace_config["metadata"] == {
        "existing_key": "existing-value",
        "operation_id": operation.operation_id,
        "operation_kind": "chat",
        "app_version": "v10",
    }
    assert method.call_args.kwargs["context"] is context
    assert method.call_args.kwargs["durability"] == "sync"
    assert config["metadata"] == {"existing_key": "existing-value"}
    assert config["tags"] == ["existing-tag"]


def test_graph_tool_execution(tmp_path):

    tools = create_tools(tmp_path / "test.db")

    model = FakeModel([
        AIMessage(
            content="",
            tool_calls=[{
                "name": "track_job",
                "args": {
                    "company": "ABC",
                    "role": "AI Engineer"
                },
                "id": "call_1"
            }]
        ),

        AIMessage(content="Job saved successfully.")
    ])

    graph = build_graph(
        model,
        tools,
        checkpointer=InMemorySaver()
    )

    thread_id = "test-thread"

    result = run_turn(
        graph,
        "Track an AI Engineer opening at ABC",
        thread_id
    )

    snapshot = graph.get_state(make_config(thread_id))

    assert len(snapshot.interrupts) == 1

    calls = snapshot.interrupts[0].value["calls"]

    assert calls[0]["name"] == "track_job"

    result = resume_approval(
        graph,
        thread_id,
        {"call_1": True}
    )

    assert result["messages"][-1].content == (
        "Job saved successfully."
    )

    assert any(
        isinstance(msg, ToolMessage)
        and msg.tool_call_id == "call_1"
        for msg in result["messages"]
    )

    assert result["model_calls"] == 2
    assert result["tool_calls_used"] == 1

    assert not graph.get_state(
        make_config(thread_id)
    ).interrupts


def test_replay_after_write_before_graph_checkpoint_does_not_duplicate(tmp_path, monkeypatch):
    db_path = tmp_path / "applications.db"
    tools = create_tools(db_path)
    model = FakeModel([
        AIMessage(content="", tool_calls=[{
            "name": "track_job",
            "args": {"company": "Example", "role": "Engineer"},
            "id": "write-once",
        }]),
        AIMessage(content="Done"),
    ])
    graph = build_graph(model, tools, checkpointer=InMemorySaver())
    run_turn(graph, "Track this role", "replay")
    original = graph_agent.execute_tool_call

    def write_then_fail(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("Simulated failure after SQLite committed")

    with monkeypatch.context() as patch:
        patch.setattr(graph_agent, "execute_tool_call", write_then_fail)
        with pytest.raises(RuntimeError, match="after SQLite committed"):
            resume_approval(graph, "replay", {"write-once": True})

    assert len(list_applications(db_path=db_path)) == 1
    result = graph.invoke(None, config=make_config("replay"), durability="sync")
    assert result["messages"][-1].content == "Done"
    assert len(list_applications(db_path=db_path)) == 1
