from langchain_core.messages import AIMessage, ToolMessage

from agent import run_agent
from tools import create_tools


class FakeModel:

    def __init__(self, responses):

        self.responses = iter(responses)
        self.histories = []

    def invoke(self, messages):

        self.histories.append(list(messages))

        return next(self.responses)

def test_agent_loop(tmp_path):

    tools = create_tools(tmp_path / "test.db")

    tool_map = {
        t.name: t
        for t in tools
    }

    record = tool_map["track_job"].invoke({
        "company": "ABC",
        "role": "AI Engineer"
    })

    app_id = record["id"]

    model = FakeModel([
        AIMessage(
            content="",
            tool_calls=[{
                "name": "list_jobs",
                "args": {},
                "id": "call_1"
            }]
        ),

        AIMessage(
            content="",
            tool_calls=[{
                "name": "update_job_status",
                "args": {
                    "application_id": app_id,
                    "status": "Applied"
                },
                "id": "call_2"
            }]
        ),

        AIMessage(content="Application updated successfully.")
    ])

    result = run_agent(
        query="Mark my ABC application as Applied",
        model_with_tools=model,
        tools=tools,
        approve_write=lambda call: True
    )

    updated = tool_map["get_job"].invoke({
        "application_id": app_id
    })

    assert updated["status"] == "Applied"

    assert len(model.histories) == 3

    assert isinstance(
        model.histories[1][-1],
        ToolMessage
    )

    assert result.content == "Application updated successfully."

def test_conversation_memory():

    model = FakeModel([
        AIMessage(content="Hello"),
        AIMessage(content="Your previous message was Hi")
    ])

    history = []

    run_agent(
        query="Hi",
        model_with_tools=model,
        tools=[],
        history=history
    )

    run_agent(
        query="What was my previous message?",
        model_with_tools=model,
        tools=[],
        history=history
    )

    second_call = model.histories[1]

    assert second_call[1].content == "Hi"
    assert second_call[2].content == "Hello"

    assert len(history) == 5