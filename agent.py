import json
import logging
import sqlite3
from time import perf_counter
from pydantic import ValidationError

from langchain_core.messages import (
    SystemMessage,
    HumanMessage,
    ToolMessage
)

from prompts import AGENT_SYSTEM_PROMPT
from observability import sample
from ops_monitoring.events import TOOL_NAMES


READ_TOOLS = {
    "get_job",
    "list_jobs",
    "analyze_job_description",
    "match_job",
    "search_job_opportunities",
    "search_web_job_leads"
}


WRITE_TOOLS = {
    "track_job",
    "update_job_status"
}


def execute_tool_call(
    call,
    tool_map,
    approve_write=None,
    operation_id=None
):

    name = call["name"]
    args = dict(call["args"])

    args.pop("operation_id", None)
    started = None

    try:

        if name not in tool_map:
            raise ValueError("Unknown tool")

        if name not in READ_TOOLS | WRITE_TOOLS:
            raise ValueError("Tool is not permitted")

        if name in WRITE_TOOLS:
            args["operation_id"] = operation_id

            if approve_write is None or not approve_write(call):

                return ToolMessage(
                    content=json.dumps({
                        "success": False,
                        "error": "Action declined by user"
                    }),
                    tool_call_id=call["id"],
                    name=name
                )

        started = perf_counter()
        result = tool_map[name].invoke(args)

        payload = {
            "success": True,
            "data": result
        }

    except (ValidationError, sqlite3.Error) as error:
        logging.warning("Tool %s failed (%s)", name, type(error).__name__)
        payload = {"success": False, "error": "Invalid tool input or storage error"}

    except (ValueError, LookupError) as e:

        payload = {
            "success": False,
            "error": str(e)
        }

    except Exception as error:

        logging.warning("Unexpected failure in tool %s (%s)", name, type(error).__name__)

        payload = {
            "success": False,
            "error": "Tool execution failed"
        }

    if started is not None:
        sample("tool", "completed" if payload["success"] else "failed", started=started,
               tool_name=name if name in TOOL_NAMES else "unknown")

    return ToolMessage(
        content=json.dumps(payload),
        tool_call_id=call["id"],
        name=name
    )


def run_agent(
    query: str,
    model_with_tools,
    tools,
    approve_write=None,
    max_steps: int = 6,
    max_tool_calls: int = 10,
    history=None
):

    if not query.strip():
        raise ValueError("Query cannot be empty")

    if max_steps < 1 or max_tool_calls < 0:
        raise ValueError("Invalid execution limits")

    tool_map = {
        t.name: t
        for t in tools
    }

    messages = (
        list(history)
        if history
        else [SystemMessage(AGENT_SYSTEM_PROMPT)]
    )

    messages.append(HumanMessage(query))

    total_calls = 0

    for step in range(max_steps):

        response = model_with_tools.invoke(messages)

        messages.append(response)

        if response.invalid_tool_calls:
            raise RuntimeError("Malformed tool call received")

        if not response.tool_calls:

            if history is not None:
                history[:] = messages

            return response

        if step == max_steps - 1:
            break

        if total_calls + len(response.tool_calls) > max_tool_calls:
            break

        for call in response.tool_calls:

            tool_result = execute_tool_call(
                call,
                tool_map,
                approve_write,
                operation_id=call["id"]
            )

            messages.append(tool_result)

            total_calls += 1

    raise RuntimeError(
        "Agent execution limit reached. "
        "Some actions may have completed. "
        "Review the tracker before retrying."
    )


def request_approval(call) -> bool:

    print("\nRequested database action:")

    print("Tool:", call["name"])

    print(json.dumps(
        call["args"],
        indent=4
    ))

    response = input("Approve action? (y/n): ")

    return response.strip().lower() == "y"
