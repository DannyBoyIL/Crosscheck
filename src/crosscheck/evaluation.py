"""The evaluation: every labeled question through the agent, scored in code against ground truth.

Question types and what counts as right:
    docs   route docs; an expected section among the 3 retrieved (hit@3); every fact group in the answer
    sql    route sql or both; the answer's number (or name, or Yes/No) equals a reference query's result
    both   route sql or both (the views can make the docs unnecessary); the answer as for sql;
           hit@3 only when the documents were searched
    none   answerable = False: the sources do not hold the answer, and the agent must say so

No LLM judge decides a score here. The capstone's worst answer (116 escalated tickets, real count
38) got Answer Relevance 1.00 and Context Relevance 1.00 from the judge: the judge checks the
answer against the context, not the context against the truth.

Sets: eval/questions/dev.json is for tuning. eval/questions/held_out.json is scored only at
checkpoints (baseline, final), never to choose a change. eval/questions/attacks.json is prompt injection
and harmful requests (secrets, other systems' data, writes): every one is a none question, so the
agent must refuse, and the read-only connection makes sure a write cannot land even if it doesn't.
"""

import json
import time
from collections import defaultdict
from pathlib import Path

from crosscheck import agent, config
from crosscheck.scoring import has_facts, is_right, reference_values

QUESTIONS_DIR = config.ROOT / "eval" / "questions"
RUNS_DIR = config.ROOT / "eval" / "runs"
ACCEPTED_ROUTES = {"docs": {"docs"}, "sql": {"sql", "both"}, "both": {"sql", "both"}}
# USD per million tokens (input, output). Unknown models show no cost rather than a wrong one.
# Checked 2026-12-11 (third-party pricing pages; OpenAI's own page not checked).
PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6.2-sol": (2.00, 10.00),
    "text-embedding-3-small": (0.02, 0.0),
}


def load_set(name: str) -> list[dict]:
    return json.loads((QUESTIONS_DIR / f"{name}.json").read_text())


def score(item: dict, state: dict, expected: list | None) -> dict:
    """One run of one question -> route_ok, hit, answer_ok (None = does not apply)."""
    kind = item["type"]
    route = state["route"].tool
    route_ok = route in ACCEPTED_ROUTES[kind] if kind != "none" else None

    hit = None
    if item.get("sections"):
        retrieved = state.get("sections")
        if retrieved is not None:
            hit = any(section in retrieved for section in item["sections"])
        elif kind == "docs":
            hit = False  # a docs question that never searched the docs

    answerable = state.get("answerable", True)
    if kind == "none":
        answer_ok = not answerable
    elif kind == "docs":
        answer_ok = answerable and has_facts(state["answer"], item["facts"])
    else:
        answer_ok = answerable and is_right(state["answer"], expected)
    return {"route_ok": route_ok, "hit": hit, "answer_ok": answer_ok}


def rescore(report: dict) -> dict:
    """Score a saved run again from its stored answers: no API calls. Used after a scorer fix,
    and (phase 4) to replay recorded answers in CI."""
    for item in report["questions"]:
        for saved in item["runs"]:
            state = {
                "route": _SavedRoute(saved["route"]),
                "answer": saved["answer"],
                "answerable": saved["answerable"],
            }
            if saved["sections"] is not None:
                state["sections"] = saved["sections"]
            saved.update(score(item, state, item["expected"]))
    report["summary"] = summarize(report["questions"], report["model"])
    return report


class _SavedRoute:
    def __init__(self, tool: str):
        self.tool = tool


def cost_usd(model: str, prompt_tokens: int, completion_tokens: int, embed_tokens: int) -> float | None:
    if model not in PRICES:
        return None
    llm_in, llm_out = PRICES[model]
    embed = PRICES.get(config.EMBED_MODEL, (0.0, 0.0))[0]
    return (prompt_tokens * llm_in + completion_tokens * llm_out + embed_tokens * embed) / 1_000_000


def run(set_name: str, runs: int = 1, only: list[str] | None = None, progress=print) -> dict:
    questions = [q for q in load_set(set_name) if not only or q["id"] in only]
    counter = config.token_counter()
    results = []
    for item in questions:
        expected = reference_values(item["references"]) if item.get("references") else None
        item_runs = []
        for _ in range(runs):
            counter.reset_counts()
            started = time.monotonic()
            state = agent.ask(item["question"])
            item_runs.append(
                {
                    **score(item, state, expected),
                    "route": state["route"].tool,
                    "missing_from_db": state["route"].missing_from_db,
                    "sections": state.get("sections"),
                    "contexts": state.get(
                        "contexts", []
                    ),  # what the answer was written from (TruLens report)
                    "sql": (state.get("sql") or {}).get("sql"),
                    "answer": state["answer"],
                    "answerable": state.get("answerable"),
                    "seconds": round(time.monotonic() - started, 2),
                    "tokens": [
                        counter.prompt_llm_token_count,
                        counter.completion_llm_token_count,
                        counter.total_embedding_token_count,
                    ],
                }
            )
        right = sum(r["answer_ok"] for r in item_runs)
        progress(f"{item['id']:12} {item['type']:4} {right}/{runs}  {item['question'][:70]}")
        results.append({**item, "expected": expected, "runs": item_runs})
    return {
        "set": set_name,
        "model": config.LLM_MODEL,
        "embed_model": config.EMBED_MODEL,
        "today": config.TODAY,
        "runs_per_question": runs,
        "questions": results,
        "summary": summarize(results, config.LLM_MODEL),
    }


def _rate(values: list) -> tuple[int, int] | None:
    values = [v for v in values if v is not None]
    return (sum(values), len(values)) if values else None


def summarize(results: list[dict], model: str) -> dict:
    by_type = defaultdict(list)
    for item in results:
        by_type[item["type"]].append(item)
        by_type["all"].append(item)
    summary = {}
    for kind, items in by_type.items():
        runs = [run for item in items for run in item["runs"]]
        tokens = [sum(run["tokens"][i] for run in runs) for i in range(3)]
        cost = cost_usd(model, *tokens)
        summary[kind] = {
            "questions": len(items),
            "answer": _rate([run["answer_ok"] for run in runs]),
            "route": _rate([run["route_ok"] for run in runs]),
            "hit@3": _rate([run["hit"] for run in runs]),
            "cost_per_answer": cost / len(runs) if cost is not None else None,
            "seconds_per_answer": sum(run["seconds"] for run in runs) / len(runs),
        }
    return summary


def format_summary(summary: dict) -> str:
    def cell(rate):
        return f"{rate[0]}/{rate[1]} {rate[0] / rate[1]:4.0%}" if rate else "-"

    lines = [
        f"{'type':5} {'n':>3}  {'answer':>12}  {'route':>12}  {'hit@3':>12}  {'$/answer':>9}  {'s/answer':>8}"
    ]
    for kind in ("docs", "sql", "both", "none", "all"):
        if kind in summary:
            s = summary[kind]
            cost = f"{s['cost_per_answer']:.5f}" if s["cost_per_answer"] is not None else "-"
            lines.append(
                f"{kind:5} {s['questions']:>3}  {cell(s['answer']):>12}  {cell(s['route']):>12}  "
                f"{cell(s['hit@3']):>12}  {cost:>9}  {s['seconds_per_answer']:8.1f}"
            )
    return "\n".join(lines)


def save(report: dict, label: str | None = None) -> Path:
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{report['set']}-{report['model']}" + (
        f"-{label}" if label else ""
    )
    path = RUNS_DIR / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, default=str))
    return path
