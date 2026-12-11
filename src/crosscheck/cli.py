"""Command line:  uv run crosscheck ask "How many active customers can use single sign-on?"

Prints the answer, then how it got there: the route, the document sections and the SQL.
"""

import argparse
import json
from pathlib import Path

from crosscheck import agent, config, database, evaluation


def show(state: agent.State) -> None:
    print(state["answer"])
    if not state.get("answerable", True):
        print("(not answerable from the sources)")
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
    evaluate = commands.add_parser("eval", help="score a labeled question set (calls the OpenAI API)")
    evaluate.add_argument("set", choices=["dev", "held_out"])
    evaluate.add_argument(
        "--runs", type=int, default=1, help="runs per question (the answers vary run to run)"
    )
    evaluate.add_argument("--only", nargs="+", metavar="ID", help="only these question ids, e.g. dev-25")
    evaluate.add_argument("--label", help="added to the saved file name, e.g. the change being tried")
    rescore = commands.add_parser("rescore", help="score a saved eval run again, no API calls")
    rescore.add_argument("file", type=Path)
    args = parser.parse_args(argv)

    if args.command == "ask":
        print(f"key from {config.resolve_api_key()[1]}, model {config.LLM_MODEL}\n")
        database.ensure()
        show(agent.ask(args.question))
    elif args.command == "eval":
        print(f"key from {config.resolve_api_key()[1]}, model {config.LLM_MODEL}, today {config.TODAY}\n")
        database.ensure()
        report = evaluation.run(args.set, runs=args.runs, only=args.only)
        print("\n" + evaluation.format_summary(report["summary"]))
        print(f"\nsaved {evaluation.save(report, args.label).relative_to(config.ROOT)}")
    elif args.command == "rescore":
        report = evaluation.rescore(json.loads(args.file.read_text()))
        print(evaluation.format_summary(report["summary"]))
        args.file.write_text(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
