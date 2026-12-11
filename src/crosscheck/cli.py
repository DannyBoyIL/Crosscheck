"""Command line:  uv run crosscheck ask "How many active customers can use single sign-on?"

Prints the answer, then how it got there: the route, the document sections and the SQL.
"""

import argparse

from crosscheck import agent, config, database


def show(state: agent.State) -> None:
    print(state["answer"])
    route = state["route"]
    print(f"\nroute: {route.tool}", end="")
    if route.missing_from_db:
        print(f"  (not in the database: {', '.join(route.missing_from_db)})", end="")
    print()
    for context in state["contexts"]:
        print("\n" + context)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="crosscheck")
    commands = parser.add_subparsers(dest="command", required=True)
    ask = commands.add_parser("ask", help="answer one question (calls the OpenAI API)")
    ask.add_argument("question")
    args = parser.parse_args(argv)

    if args.command == "ask":
        print(f"key from {config.resolve_api_key()[1]}, model {config.LLM_MODEL}\n")
        database.ensure()
        show(agent.ask(args.question))


if __name__ == "__main__":
    main()
