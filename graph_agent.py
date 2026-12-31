from contextlib import contextmanager
import json

from filelock import FileLock, Timeout
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, RetryPolicy, interrupt
from uuid import uuid4

from agent import WRITE_TOOLS, execute_tool_call
from agent_context import AgentContext
from context_manager import select_context
from observability import Operation, build_trace_config, invoke_model, sample
from ops_monitoring.events import TOOL_NAMES
from personalized_search import (
    DISCOVERY_TOOL, GENERIC_WEB_TOOL, discovery_context, fallback_discovery_answer,
    identify_personalized_search,
)
from progress import emit_progress
from prompts import AGENT_SYSTEM_PROMPT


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

    def current_request(state, context):
        if context is None or not context.loaded:
            return None, ()
        messages = state["messages"]
        for index in range(len(messages) - 1, -1, -1):
            message = messages[index]
            if isinstance(message, HumanMessage) and isinstance(message.content, str):
                return identify_personalized_search(message.content), messages[index + 1:]
        return None, ()

    def dispatch(call, search, context, **kwargs):
        name = call["name"]
        if search is None or name not in {GENERIC_WEB_TOOL, DISCOVERY_TOOL}:
            return execute_tool_call(call, tool_map, **kwargs)
        if context.profile is None:
            sample("discovery_route", None, search_path="blocked_missing_profile")
            return ToolMessage(
                content=json.dumps({"success": False, "error": "No profile is saved. Import your résumé and save the draft in Profile to check job fit."}),
                tool_call_id=call["id"], name=name,
            )
        generic = name == GENERIC_WEB_TOOL
        sample("discovery_route", None, search_path="redirected" if generic else "personalized")
        args = search.tool_arguments(call["args"], allow_web=GENERIC_WEB_TOOL in tool_map, from_generic=generic)
        with discovery_context(search):
            result = execute_tool_call({**call, "name": DISCOVERY_TOOL, "args": args}, tool_map, **kwargs)
        # A Gemini function response must keep the name and ID of the model's
        # original proposal. The tool payload identifies the verified results.
        return result.model_copy(update={"name": name}) if generic else result

    def call_model(state: AgentState, runtime: Runtime[AgentContext]):
        context = runtime.context
        search, turn = current_request(state, context)
        profile_context = context.model_context_message() if context is not None else ""

        messages = [
            SystemMessage(AGENT_SYSTEM_PROMPT + profile_context),
            *select_context(
                state["messages"],
                max_tokens=8000
            )
        ]

        emit_progress(
            "model",
            "started"
        )

        response = invoke_model(model_with_tools.invoke, messages, category="agent_model")

        emit_progress(
            "model",
            "finished"
        )

        usage = response.usage_metadata or {}

        if response.invalid_tool_calls:
            raise RuntimeError("Malformed tool call received")

        ids = [call["id"] for call in response.tool_calls]

        if not all(ids) or len(ids) != len(set(ids)):
            raise RuntimeError("Invalid tool call IDs")
        for call in response.tool_calls:
            name = call["name"]
            sample("tool_selection", None, tool_name=name if name in TOOL_NAMES else "unknown")

        tools_used = state["tool_calls_used"]
        if search is not None and not response.tool_calls and not any(
            isinstance(message, ToolMessage) and message.name in {DISCOVERY_TOOL, GENERIC_WEB_TOOL}
            for message in turn
        ):
            if context.profile is None:
                sample("discovery_route", None, search_path="blocked_missing_profile")
                response = AIMessage(content="There is no saved profile yet. Import your résumé and save the draft in Profile so I can check job fit.")
            elif DISCOVERY_TOOL in tool_map and tools_used < max_tool_calls:
                if search.roles or context.preferences and context.preferences.role_keywords:
                    result = dispatch({"name": DISCOVERY_TOOL, "id": str(uuid4()), "args": {}}, search, context)
                    response = AIMessage(content=fallback_discovery_answer(json.loads(result.content)))
                    tools_used += 1
                else:
                    response = AIMessage(content="Which job titles or roles should I search for and compare against your saved profile?")
            else:
                response = AIMessage(content="I could not complete a verified personalized search in this turn.")

        return {
            "messages": [response],
            "model_calls": state["model_calls"] + 1,
            "tool_calls_used": tools_used,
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

    def call_tools(state: AgentState, runtime: Runtime[AgentContext]):

        response = state["messages"][-1]
        context = runtime.context
        search, _ = current_request(state, context)

        approvals = state.get("write_approvals", {})

        results = []

        for call in response.tool_calls:

            emit_progress(
                "tool",
                "started",
                tool=call["name"]
            )

            result = dispatch(
                call,
                search,
                context,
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
                "args": {key: value for key, value in call["args"].items() if key != "operation_id"}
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

    builder = StateGraph(
        AgentState,
        context_schema=AgentContext
    )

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

    return builder.compile(checkpointer=checkpointer)


def make_config(thread_id: str):

    return {
        "configurable": {
            "thread_id": thread_id
        },
        "recursion_limit": 20
    }


class ThreadConflictError(Exception):
    pass


def run_turn(
    graph, query: str, thread_id: str, *, stream=False, context=None,
    operation: Operation | None = None,
):
    if not query.strip():
        raise ValueError("Query cannot be empty")

    config = make_config(thread_id)
    snapshot = graph.get_state(config)
    if snapshot.next or snapshot.interrupts:
        raise ThreadConflictError("Previous execution is not complete")

    messages = snapshot.values.get("messages", [])
    if messages:
        previous = messages[-1]
        if (
            not isinstance(previous, AIMessage)
            or previous.tool_calls
            or previous.invalid_tool_calls
        ):
            raise ThreadConflictError("Previous conversation turn is incomplete")

    return execute_graph(
        graph,
        {
            "messages": [HumanMessage(query)],
            "model_calls": 0,
            "tool_calls_used": 0,
            "write_approvals": {},
            "write_batch_id": "",
            "input_tokens": 0,
            "output_tokens": 0,
            "usage_reports": 0,
        },
        config,
        stream=stream,
        context=context,
        operation=operation,
    )


def resume_approval(
    graph, thread_id: str, decisions: dict[str, bool], *,
    stream=False, context=None, interrupt_id=None, operation: Operation | None = None,
):
    config = make_config(thread_id)
    pending = graph.get_state(config).interrupts
    if len(pending) != 1 or (interrupt_id and pending[0].id != interrupt_id):
        raise ThreadConflictError("Approval is stale or invalid")

    calls = pending[0].value["calls"]
    if set(decisions) != {call["id"] for call in calls}:
        raise ValueError("Approval decisions are incomplete")

    if any(type(value) is not bool for value in decisions.values()):
        raise ValueError("Decisions must be boolean")

    return execute_graph(
        graph,
        Command(resume={pending[0].id: {"decisions": decisions}}),
        config,
        stream=stream,
        context=context,
        operation=operation,
    )


def execute_graph(
    graph, graph_input, config, *, stream=False, context=None,
    operation: Operation | None = None,
):
    if operation is not None:
        config = build_trace_config(existing_config=config, operation=operation)

    if stream:
        return graph.stream(
            graph_input, config=config, context=context,
            stream_mode="custom", version="v2", durability="sync",
        )

    return graph.invoke(
        graph_input, config=config, context=context, durability="sync",
    )


@contextmanager
def open_thread_execution(storage, thread_id, graph_factory, *, lock_timeout=0):
    # The caller has already resolved thread ownership in its configured auth store.
    storage.directory.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(storage.directory / f"thread-{thread_id}.lock"), timeout=lock_timeout)
    try:
        lock.acquire()
    except Timeout as error:
        raise ThreadConflictError("Conversation is already running") from error

    try:
        with SqliteSaver.from_conn_string(str(storage.checkpoints_db)) as checkpointer:
            yield graph_factory(storage, checkpointer)
    finally:
        lock.release()
