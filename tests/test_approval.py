import pytest

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from tools import create_tools
from graph_agent import build_graph, run_turn, resume_approval


class FakeModel:

    def __init__(self, approved):

        self.responses = iter([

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

            AIMessage(
                content=(
                    "Job saved"
                    if approved
                    else "Action declined"
                )
            )
        ])

    def invoke(self, messages):

        return next(self.responses)


@pytest.mark.parametrize("approved", [True, False])
def test_human_approval(tmp_path, approved):

    tools = create_tools(tmp_path / "test.db")

    tool_map = {
        t.name: t
        for t in tools
    }

    graph = build_graph(
        FakeModel(approved),
        tools,
        checkpointer=InMemorySaver()
    )

    result = run_turn(
        graph,
        "Save the ABC job",
        "test-thread"
    )

    assert result["__interrupt__"]

    assert tool_map["list_jobs"].invoke({}) == []

    resume_approval(
        graph,
        "test-thread",
        {"call_1": approved}
    )

    records = tool_map["list_jobs"].invoke({})

    assert len(records) == int(approved)