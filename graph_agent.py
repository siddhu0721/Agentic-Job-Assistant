from langgraph.graph import (
    StateGraph,
    MessagesState,
    START,
    END
)

from langchain_core.messages import (
    SystemMessage,
    HumanMessage,
    AIMessage
)

from langgraph.types import interrupt, Command

from prompts import AGENT_SYSTEM_PROMPT
from agent import execute_tool_call, WRITE_TOOLS
from uuid import uuid4
from langgraph.types import RetryPolicy

from context_manager import select_context
from progress import emit_progress


class AgentState(MessagesState):

    model_calls: int

    tool_calls_used: int

    write_approvals: dict[str, bool]

    write_batch_id: str

    input_tokens: int

    output_tokens: int

    usage_reports: int


def build_graph(
    model_with_tools,
    tools,
    max_steps=6,
    max_tool_calls=10,
    checkpointer=None
):
    if checkpointer is None:
        raise ValueError(
            "A checkpointer is required for resumable approvals"
        )

    if max_steps < 1 or max_tool_calls < 0:
        raise ValueError("Invalid execution limits")

    tool_map = {
        t.name: t
        for t in tools
    }

    def call_model(state: AgentState):

        messages = [
            SystemMessage(AGENT_SYSTEM_PROMPT),
            *select_context(
                state["messages"],
                max_tokens=8000
            )
        ]

        emit_progress(
            "model",
            "started"
        )

        response = model_with_tools.invoke(messages)

        emit_progress(
            "model",
            "finished"
        )

        usage = response.usage_metadata or {}

        if response.invalid_tool_calls:
            raise RuntimeError("Malformed tool call received")

        ids = [call["id"] for call in response.tool_calls]

        if None in ids or len(ids) != len(set(ids)):
            raise RuntimeError("Invalid tool call IDs")

        return {
            "messages": [response],
            "model_calls": state["model_calls"] + 1,
            "write_approvals": {},
            "write_batch_id": str(uuid4()),
            "input_tokens": (
                state.get("input_tokens", 0)
                + usage.get("input_tokens", 0)
            ),

            "output_tokens": (
                state.get("output_tokens", 0)
                + usage.get("output_tokens", 0)
            ),

            "usage_reports": (
                state.get("usage_reports", 0)
                + int(bool(usage))
            )
        }

    def call_tools(state: AgentState):

        response = state["messages"][-1]

        approvals = state.get("write_approvals", {})

        results = []

        for call in response.tool_calls:

            emit_progress(
                "tool",
                "started",
                tool=call["name"]
            )

            result = execute_tool_call(
                call,
                tool_map,
                approve_write=lambda c: (
                    approvals.get(c["id"]) is True
                ),
                operation_id=f'{state["write_batch_id"]}:{call["id"]}'
            )

            emit_progress(
                "tool",
                "finished",
                tool=call["name"]
            )

            results.append(result)

        return {
            "messages": results,
            "tool_calls_used": (
                state["tool_calls_used"] + len(results)
            )
        }

    def route_after_model(state: AgentState):

        response = state["messages"][-1]

        calls = response.tool_calls

        if not calls:
            return "done"

        if state["model_calls"] >= max_steps:
            raise RuntimeError("Model execution limit reached")

        if state["tool_calls_used"] + len(calls) > max_tool_calls:
            raise RuntimeError("Tool execution limit reached")

        if any(
            call["name"] in WRITE_TOOLS
            for call in calls
        ):
            return "review"

        return "tools"

    def review_tools(state: AgentState):

        response = state["messages"][-1]

        writes = [
            {
                "id": call["id"],
                "name": call["name"],
                "args": call["args"]
            }
            for call in response.tool_calls
            if call["name"] in WRITE_TOOLS
        ]

        decision = interrupt({
            "type": "tool_approval",
            "calls": writes
        })

        supplied = (
            decision.get("decisions", {})
            if isinstance(decision, dict)
            else {}
        )

        if not isinstance(supplied, dict):
            supplied = {}

        approvals = {
            call["id"]: supplied.get(call["id"]) is True
            for call in writes
        }

        return {
            "write_approvals": approvals
        }

    builder = StateGraph(AgentState)

    builder.add_node("model", call_model, retry_policy=RetryPolicy(
            max_attempts=2,
            initial_interval=1.0,
            backoff_factor=2.0,
            retry_on=(
                TimeoutError,
                ConnectionError
            )
        )
    )

    builder.add_node("review", review_tools)

    builder.add_node("tools", call_tools)

    builder.add_edge(START, "model")

    builder.add_conditional_edges(
        "model",
        route_after_model,
        {
            "done": END,
            "review": "review",
            "tools": "tools"
        }
    )

    builder.add_edge("review", "tools")

    builder.add_edge("tools", "model")

    return builder.compile(
        checkpointer=checkpointer
    )


def make_config(thread_id: str):

    return {
        "configurable": {
            "thread_id": thread_id
        },
        "recursion_limit": 20
    }


def run_turn(graph, query: str, thread_id: str):

    if not query.strip():
        raise ValueError("Query cannot be empty")

    config = make_config(thread_id)

    snapshot = graph.get_state(config)

    messages = snapshot.values.get("messages", [])

    if snapshot.next:
        raise RuntimeError(
            "This thread has unfinished execution. "
            "Review the tracker before continuing."
        )

    if messages:
        last = messages[-1]

        if (
            not isinstance(last, AIMessage)
            or last.tool_calls
            or last.invalid_tool_calls
        ):
            raise RuntimeError(
                "Previous conversation turn is incomplete"
            )

    return execute_graph(
        graph,
        input_state,
        config,
        stream=stream
    )

def resume_approval(
    graph,
    thread_id: str,
    decisions: dict[str, bool]
):

    config = make_config(thread_id)

    snapshot = graph.get_state(config)

    pending = snapshot.interrupts

    if len(pending) != 1:
        raise ValueError(
            "Expected one pending approval request"
        )

    calls = pending[0].value["calls"]

    expected_ids = {
        call["id"]
        for call in calls
    }

    if set(decisions) != expected_ids:
        raise ValueError("Approval decisions are incomplete")

    if not all(
        type(value) is bool
        for value in decisions.values()
    ):
        raise ValueError("Decisions must be boolean")

    return execute_graph(
        graph,

        Command(
            resume={
                "decisions": decisions
            }
        ),

        config,

        stream=stream
    )


def execute_graph(
    graph,
    graph_input,
    config,
    *,
    stream: bool = False
):

    if stream:

        return graph.stream(
            graph_input,
            config=config,
            stream_mode="custom",
            version="v2"
        )

    return graph.invoke(
        graph_input,
        config=config
    )