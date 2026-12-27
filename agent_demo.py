from llm import model
from tools import create_tools
from agent import run_agent, request_approval


def main():

    tools = create_tools(
        db_path="data/demo_applications.db",
        profile_path="data/demo_profile.json"
    )

    model_with_tools = model.bind_tools(tools)

    history = []

    print("Job Search Assistant")
    print("Type /exit to quit or /reset to clear memory.")

    while True:

        query = input("\nYou: ").strip()

        if query.lower() == "/exit":
            break

        if query.lower() == "/reset":

            history.clear()

            print("Conversation memory cleared.")

            continue

        if not query:
            continue

        try:

            response = run_agent(
                query=query,
                model_with_tools=model_with_tools,
                tools=tools,
                approve_write=request_approval,
                history=history
            )

            print("\nAgent:", response.content)

        except Exception as e:

            print(f"Agent failed: {e}")


if __name__ == "__main__":
    main()