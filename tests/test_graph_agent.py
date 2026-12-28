from langchain_core.messages import AIMessage

from graph_agent import build_graph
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