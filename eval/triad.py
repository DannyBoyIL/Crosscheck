"""The RAG triad from TruLens, as a report next to the ground-truth eval. It is not a gate.

    uv run --group report python eval/triad.py eval/runs/<run>.json

For the first run of every question in a saved eval run, an LLM judge (TruLens's OpenAI
provider) scores 0 to 1:
    groundedness       is every claim in the answer supported by the context?
    context relevance  is the retrieved context relevant to the question? (mean over the blocks)
    answer relevance   does the answer address the question?

Then it puts the judge next to the ground truth: right answers the judge scored low, and wrong
answers it scored high. The second list is why the judge is not the gate. In the capstone an answer
of 116 escalated tickets (the real count was 38) scored 1.00 for both relevance measures.

Uses TruLens's feedback functions directly, without its tracing and dashboard: the agent is
already traced in our own run files, and the tracing layer (OTEL mode) is where most of the
capstone's TruLens problems came from.

The judge is gpt-4o-mini, a different model from the app's (gpt-6-luna): a model grading its own
answers is the capstone's other weak point.
"""

import argparse
import json
import ssl
import statistics
import time
from collections import defaultdict
from pathlib import Path

import certifi

# TruLens calls nltk.download("punkt_tab") for groundedness; the python.org Python on macOS has no
# CA certificates, so that download fails and every groundedness score comes back empty.
ssl._create_default_https_context = lambda: ssl.create_default_context(cafile=certifi.where())

from trulens.core.metric.metric import GroundednessConfigs  # noqa: E402
from trulens.providers.openai import OpenAI as Judge  # noqa: E402

from crosscheck import config  # noqa: E402

JUDGE_MODEL = "gpt-4o-mini"
LOW, HIGH = 0.67, 0.67  # on a 0-1 scale rescaled from the judges' 0-3


def judge_one(judge: Judge, question: str, answer: str, contexts: list[str]) -> dict:
    source = "\n\n".join(contexts)
    # Without these settings a correct bare-list answer had every statement dropped as "trivial"
    # and scored 0 (capstone lesson 4).
    configs = GroundednessConfigs(use_sent_tokenize=True, filter_trivial_statements=False)
    grounded, g_reasons = judge.groundedness_measure_with_cot_reasons(
        source, answer, groundedness_configs=configs
    )
    context_scores = [judge.context_relevance_with_cot_reasons(question, block)[0] for block in contexts]
    relevance, r_reasons = judge.relevance_with_cot_reasons(question, answer)
    return {
        "groundedness": grounded,
        "context_relevance": statistics.mean(context_scores) if context_scores else None,
        "answer_relevance": relevance,
        "reasons": {"groundedness": g_reasons, "answer_relevance": r_reasons},
    }


def mean(values: list) -> str:
    values = [v for v in values if v is not None]
    return f"{statistics.mean(values):.2f}" if values else "-"


def scores_text(row: dict) -> str:
    context = row["context_relevance"]
    context = f"{context:.2f}" if context is not None else "  - "
    return f"G {row['groundedness']:.2f}  CR {context}  AR {row['answer_relevance']:.2f}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path, help="a saved eval run (eval/runs/*.json) that has contexts")
    args = parser.parse_args()

    args.run = args.run.resolve()
    report = json.loads(args.run.read_text())
    judge = Judge(model_engine=JUDGE_MODEL, api_key=config.resolve_api_key()[0])
    print(f"judging {args.run.name} ({report['model']} answers) with {JUDGE_MODEL}\n")

    rows = []
    for item in report["questions"]:
        run = item["runs"][0]
        if "contexts" not in run:
            raise SystemExit("this run has no contexts: rerun `crosscheck eval` to record them")
        scores = judge_one(judge, item["question"], run["answer"], run["contexts"])
        row = {"id": item["id"], "type": item["type"], "question": item["question"],
               "answer": run["answer"], "right": run["answer_ok"], **scores}  # fmt: skip
        rows.append(row)
        verdict = "right" if row["right"] else "WRONG"
        print(f"{row['id']:12} {verdict:5}  {scores_text(row)}  {row['question'][:55]}")

    by_type = defaultdict(list)
    for row in rows:
        by_type[row["type"]].append(row)
        by_type["all"].append(row)
    print(f"\n{'type':5} {'n':>3}  {'ground truth':>12}  {'G':>5}  {'CR':>5}  {'AR':>5}")
    for kind in ("docs", "sql", "both", "none", "all"):
        if kind in by_type:
            group = by_type[kind]
            truth = f"{sum(row['right'] for row in group)}/{len(group)}"
            means = [
                mean([row[key] for row in group])
                for key in ("groundedness", "context_relevance", "answer_relevance")
            ]
            print(f"{kind:5} {len(group):>3}  {truth:>12}  {means[0]:>5}  {means[1]:>5}  {means[2]:>5}")

    low_but_right = [r for r in rows if r["right"] and min(r["groundedness"], r["answer_relevance"]) < LOW]
    high_but_wrong = [
        r for r in rows if not r["right"] and min(r["groundedness"], r["answer_relevance"]) >= HIGH
    ]
    print(f"\nRight by ground truth, judge below {LOW} on G or AR: {len(low_but_right)}")
    for row in low_but_right:
        print(f"  {row['id']:12} {scores_text(row)}  {row['answer'][:80]}")
    print(f"Wrong by ground truth, judge at least {HIGH} on both G and AR: {len(high_but_wrong)}")
    for row in high_but_wrong:
        print(f"  {row['id']:12} {scores_text(row)}  {row['answer'][:80]}")

    out = args.run.with_name(f"{time.strftime('%Y%m%d-%H%M%S')}-triad-{args.run.stem}.json")
    out.write_text(
        json.dumps({"run": args.run.name, "judge": JUDGE_MODEL, "rows": rows}, indent=2, default=str)
    )
    print(f"\nsaved {out.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
