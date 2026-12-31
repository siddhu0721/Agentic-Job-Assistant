from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver

from llm import get_model
from tools import create_tools
from graph_agent import (
    build_graph,
    make_config,
    run_turn,
    resume_approval
)


def main():

    Path("data").mkdir(exist_ok=True)

    tools = create_tools(
        db_path="data/demo_applications.db",
        profile_path="data/demo_profile.json"
    )

    model_with_tools = get_model().bind_tools(tools)

    thread_id = input(
        "Enter thread ID (default: demo): "
    ).strip() or "demo"

    with SqliteSaver.from_conn_string(
        "data/hitl_checkpoints.db"
    ) as checkpointer:

        graph = build_graph(
            model_with_tools,
            tools,
            checkpointer=checkpointer
        )

        print("\nJob Search Assistant")
        print("Thread:", thread_id)
        print("Commands: /new, /exit")

        while True:

            snapshot = graph.get_state(
                make_config(thread_id)
            )

            if snapshot.interrupts:

                pending = snapshot.interrupts[0]

                decisions = {}

                for call in pending.value["calls"]:

                    print("\nRequested action:", call["name"])
                    print("Arguments:", call["args"])

                    while True:

                        answer = input(
                            "Approve? (y/n) or /exit: "
                        ).strip().lower()

                        if answer in {"y", "n", "/exit"}:
                            break

                        print("Invalid input.")

                    if answer == "/exit":
                        return

                    decisions[call["id"]] = answer == "y"

                result = resume_approval(
                    graph,
                    thread_id,
                    decisions
                )

                if not graph.get_state(
                    make_config(thread_id)
                ).interrupts:

                    print(
                        "Agent:",
                        result["messages"][-1].content
                    )

                continue

            query = input("\nYou: ").strip()

            if query == "/exit":
                break

            if query == "/new":

                thread_id = str(uuid4())

                print("New thread:", thread_id)

                continue

            if not query:
                continue

            result = run_turn(
                graph,
                query,
                thread_id
            )

            if not graph.get_state(
                make_config(thread_id)
            ).interrupts:

                print(
                    "Agent:",
                    result["messages"][-1].content
                )


if __name__ == "__main__":

    try:
        main()

    except Exception as e:
        print(f"Application error: {e}")
