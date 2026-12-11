"""Phase 1 parity check: does the port answer the capstone's "both" questions as well as the capstone?

    uv run python eval/parity.py            3 runs per question (about 220 OpenAI calls, a few cents)
    uv run python eval/parity.py --runs 1

Capstone, same model (gpt-4o-mini), with the DB views: A 27/30, B 19/24.
Differences on purpose: OpenAI embeddings instead of local bge-small, no reranker, a frozen clock.
Each run is saved to var/parity/<timestamp>.json, so the wrong answers can be read afterwards.
"""

import argparse
import json
import time
from collections import Counter

from crosscheck import agent, config, database
from crosscheck.scoring import is_right, reference_values

CAPSTONE = {"A": (27, 30), "B": (19, 24)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()

    print(f"key from {config.resolve_api_key()[1]}, model {config.LLM_MODEL}, today {config.TODAY}\n")
    database.ensure()
    sets = json.loads((config.ROOT / "eval" / "parity_questions.json").read_text())
    report = {"model": config.LLM_MODEL, "embed_model": config.EMBED_MODEL, "runs": args.runs, "sets": {}}

    for name in ("A", "B"):
        print(f"=== set {name} ===")
        rows, right_total = [], 0
        for i, item in enumerate(sets[name], 1):
            expected = reference_values(item["references"])
            runs = []
            for _ in range(args.runs):
                state = agent.ask(item["question"])
                runs.append(
                    {
                        "right": is_right(state["answer"], expected),
                        "route": state["route"].tool,
                        "answer": state["answer"],
                        "sql": state.get("sql", {}).get("sql"),
                    }
                )
            right = sum(run["right"] for run in runs)
            right_total += right
            routes = "+".join(f"{r}x{n}" for r, n in sorted(Counter(run["route"] for run in runs).items()))
            shown = " or ".join(f"{v:g}" if isinstance(v, float) else v for v in expected)
            print(f"{i:2} {shown:>6}  {right}/{args.runs}  {routes:>12}  {item['question'][:62]}")
            rows.append({"question": item["question"], "expected": expected, "runs": runs})
        n = args.runs * len(sets[name])
        capstone_right, capstone_n = CAPSTONE[name]
        print(
            f"   total {right_total}/{n}  ({right_total / n:.0%}; capstone {capstone_right}/{capstone_n}, "
            f"{capstone_right / capstone_n:.0%})\n"
        )
        report["sets"][name] = {"right": right_total, "n": n, "questions": rows}

    out = config.VAR_DIR / "parity" / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, default=str))
    print(f"saved {out.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
