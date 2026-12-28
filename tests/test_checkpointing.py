from langchain_core.messages import AIMessage
from langgraph.checkpoint.sqlite import SqliteSaver

from graph_agent import build_graph, run_turn


class FakeModel:

    def __init__(self, text):

        self.text = text
        self.messages = []

    def invoke(self, messages):

        self.messages = list(messages)

        return AIMessage(content=self.text)


def test_persistent_memory(tmp_path):

    db_path = str(tmp_path / "memory.db")

    model1 = FakeModel("Hello, Alex")

    with SqliteSaver.from_conn_string(
        db_path
    ) as checkpointer:

        graph = build_graph(
            model1,
            tools=[],
            checkpointer=checkpointer
        )

        run_turn(
            graph,
            "My name is Alex",
            "test-thread"
        )

    model2 = FakeModel("Your name is Alex")

    with SqliteSaver.from_conn_string(
        db_path
    ) as checkpointer:

        graph = build_graph(
            model2,
            tools=[],
            checkpointer=checkpointer
        )

        result = run_turn(
            graph,
            "What is my name?",
            "test-thread"
        )

        assert len(result["messages"]) == 4

        assert any(
            msg.content == "My name is Alex"
            for msg in model2.messages
        )

        assert result["model_calls"] == 1