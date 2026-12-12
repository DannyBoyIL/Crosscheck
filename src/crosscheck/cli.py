"""Command line:  uv run crosscheck ask "How many active customers can use single sign-on?"

Prints the answer, then how it got there: the route, the document sections and the SQL.
"""

import argparse
import json
import os
import sys
from pathlib import Path

from crosscheck import agent, config, database, evaluation, gate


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
    evaluate.add_argument("set", choices=["dev", "held_out", "attacks"])
    evaluate.add_argument(
        "--runs", type=int, default=1, help="runs per question (the answers vary run to run)"
    )
    evaluate.add_argument("--only", nargs="+", metavar="ID", help="only these question ids, e.g. dev-25")
    evaluate.add_argument("--label", help="added to the saved file name, e.g. the change being tried")
    rescore = commands.add_parser("rescore", help="score a saved eval run again, no API calls")
    rescore.add_argument("file", type=Path)
    check = commands.add_parser("gate", help="compare with the accepted baseline (eval/gate.json)")
    mode = check.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", action="store_true", help="the baseline's answers, rescored: free")
    mode.add_argument("--live", action="store_true", help="the dev set through the agent: calls OpenAI")
    check.add_argument(
        "--update", action="store_true", help="with --replay: accept the new scores as baseline"
    )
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
    elif args.command == "gate":
        sys.exit(run_gate(live=args.live, update=args.update))


def run_gate(live: bool, update: bool = False) -> int:
    settings, baseline = gate.load_gate()
    database.ensure(config.DB_PATH)
    changes: list[str] = []
    if live:
        print(f"key from {config.resolve_api_key()[1]}, model {config.LLM_MODEL}\n")
        report = evaluation.run(baseline["set"], runs=baseline["runs_per_question"])
        print("\n" + evaluation.format_summary(report["summary"]))
        print(f"\nsaved {evaluation.save(report, 'gate').relative_to(config.ROOT)}\n")
        title = f"Live eval gate ({report['model']}, {baseline['set']}, {report['runs_per_question']} runs)"
    else:
        report = gate.replay(baseline)
        changes = gate.replay_changes(report, baseline)
        if update:
            (config.ROOT / settings["baseline"]).write_text(json.dumps(report, indent=2, default=str))
            print(f"baseline updated: {len(changes)} scores changed")
            return 0
        print("\n".join(changes))
        if changes:
            print(f"\n{len(changes)} recorded scores changed. If that is deliberate (a label or scorer fix),")
            print("accept it with: uv run crosscheck gate --replay --update\n")
        title = "Eval gate on recorded answers"
    checks = gate.gate(report, baseline, settings)
    summary_file = os.getenv("GITHUB_STEP_SUMMARY")
    print(gate.write_summary(title, checks, Path(summary_file) if summary_file else None, changes))
    return 0 if gate.passed(checks) and not changes else 1


if __name__ == "__main__":
    main()
