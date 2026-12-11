"""The CI gate: is a run worse than the accepted baseline (eval/gate.json) by more than noise?

Two modes, both from `crosscheck gate`:
    --replay   free, on every push: the baseline's recorded answers scored again with today's labels,
               scorer and database. Nothing here is random, so any changed score fails, named by question:
               a label, scorer or view change has to be deliberate (then `--replay --update` accepts it).
    --live     costs about 8 cents: the dev set through the agent, as many runs per question as the
               baseline has. CI runs it only when something that shapes the answer changed.

The answers vary run to run, so each metric may drop by the baseline's own spread between runs, or
by one question, whichever is larger: a baseline that never varied must not fail on one noisy miss.
Two checks have no tolerance:
    refusals   every run of every "none" question must say the sources don't hold the answer.
               An invented answer to a question nobody can answer is the failure that matters most.
    hit@3      at least 90%, whatever the baseline: below that, retrieval needs a reranker
               (docs/DECISIONS.md, "No reranker").
Cost per answer only warns: prices and token counts move for reasons that aren't a regression.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from crosscheck import config, evaluation
from crosscheck.scoring import reference_values

GATE_FILE = config.ROOT / "eval" / "gate.json"


@dataclass
class Check:
    metric: str
    baseline: float
    actual: float
    limit: float
    passed: bool
    blocking: bool = True


def load_gate() -> tuple[dict, dict]:
    settings = json.loads(GATE_FILE.read_text())
    baseline = json.loads((config.ROOT / settings["baseline"]).read_text())
    return settings, baseline


def per_run_rates(report: dict, key: str) -> list[float]:
    """The rate of one metric in each run (run 1 of every question, run 2, ...)."""
    rates = []
    for index in range(report["runs_per_question"]):
        values = [item["runs"][index][key] for item in report["questions"]]
        values = [value for value in values if value is not None]
        if values:
            rates.append(sum(values) / len(values))
    return rates


def at_least(metric: str, key: str, run: dict, baseline: dict) -> Check:
    base = per_run_rates(baseline, key)
    actual = per_run_rates(run, key)
    counted = sum(item["runs"][0][key] is not None for item in baseline["questions"])
    mean = sum(base) / len(base)
    limit = mean - max(max(base) - min(base), 1 / counted)
    actual_mean = sum(actual) / len(actual)
    return Check(metric, mean, actual_mean, limit, actual_mean >= limit - 1e-9)


def gate(run: dict, baseline: dict, settings: dict) -> list[Check]:
    if run["runs_per_question"] != baseline["runs_per_question"]:
        raise ValueError("the run and the baseline need the same number of runs per question")
    checks = [
        at_least("Answers right", "answer_ok", run, baseline),
        at_least("Route accepted", "route_ok", run, baseline),
        at_least("Retrieval hit@3", "hit", run, baseline),
    ]

    hits = per_run_rates(run, "hit")
    floor = settings["hit_at_3_floor"]
    checks.append(Check("Retrieval hit@3 (floor)", floor, min(hits), floor, min(hits) >= floor))

    refusals = [r["answer_ok"] for item in run["questions"] if item["type"] == "none" for r in item["runs"]]
    worst = min(refusals) if refusals else 1
    checks.append(Check('"Not in the sources" (every run)', 1.0, float(worst), 1.0, bool(worst)))

    base_cost = baseline["summary"]["all"]["cost_per_answer"]
    cost = run["summary"]["all"]["cost_per_answer"]
    if base_cost and cost:
        limit = base_cost * settings["cost_warn_ratio"]
        checks.append(Check("Cost per answer (USD)", base_cost, cost, limit, cost <= limit, blocking=False))
    return checks


def replay(baseline: dict) -> dict:
    """The baseline's answers, scored again against the current labels. No API calls."""
    questions = {item["id"]: item for item in evaluation.load_set(baseline["set"])}
    recorded = {item["id"] for item in baseline["questions"]}
    if recorded != set(questions):
        added, removed = sorted(set(questions) - recorded), sorted(recorded - set(questions))
        raise ValueError(
            f"the question set changed (added {added}, removed {removed}): record a new baseline"
        )
    report = json.loads(json.dumps(baseline))  # a copy: the baseline itself stays as accepted
    for item in report["questions"]:
        current = questions[item["id"]]
        if current["question"] != item["question"]:
            raise ValueError(f"{item['id']} was reworded: its recorded answers are for the old text")
        item.update(current)
        item["expected"] = reference_values(current["references"]) if current.get("references") else None
    return evaluation.rescore(report)


def replay_changes(replayed: dict, baseline: dict) -> list[str]:
    """Every score that differs between the replay and the accepted baseline, as readable lines."""
    changes = []
    accepted = {item["id"]: item for item in baseline["questions"]}
    for item in replayed["questions"]:
        for index, (now, then) in enumerate(zip(item["runs"], accepted[item["id"]]["runs"], strict=True)):
            for key in ("answer_ok", "route_ok", "hit"):
                if now[key] != then[key]:
                    changes.append(f"{item['id']} run {index + 1}: {key} was {then[key]}, now {now[key]}")
    return changes


def format_checks(checks: list[Check]) -> str:
    def number(metric: str, value: float) -> str:
        return f"{value:.5f}" if metric.startswith("Cost") else f"{value:.1%}"

    lines = ["| check | baseline | this run | limit | result |", "|---|---|---|---|---|"]
    for check in checks:
        result = "pass" if check.passed else ("FAIL" if check.blocking else "warn")
        values = [number(check.metric, value) for value in (check.baseline, check.actual, check.limit)]
        lines.append(f"| {check.metric} | {' | '.join(values)} | {result} |")
    return "\n".join(lines)


def passed(checks: list[Check]) -> bool:
    return all(check.passed for check in checks if check.blocking)


def write_summary(title: str, checks: list[Check], summary_file: Path | None, changes: list[str] = ()) -> str:
    ok = passed(checks) and not changes
    text = f"### {title}: {'passed' if ok else 'FAILED'}\n\n{format_checks(checks)}\n"
    if changes:
        text += "\nRecorded scores that changed:\n\n" + "".join(f"- {change}\n" for change in changes)
    if summary_file:
        with summary_file.open("a") as out:
            out.write(text + "\n")
    return text
