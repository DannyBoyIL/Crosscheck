"""The CI gate, on the committed baseline and on edited copies of it. No API calls."""

import copy
import json

import pytest

from crosscheck import cli, evaluation, gate


@pytest.fixture(scope="module")
def accepted():
    return gate.load_gate()


def edited(baseline: dict, change) -> dict:
    """A copy of the baseline with some runs changed, rescored as a live run would be."""
    run = copy.deepcopy(baseline)
    for item in run["questions"]:
        for saved in item["runs"]:
            change(item, saved)
    run["summary"] = evaluation.summarize(run["questions"], run["model"])
    return run


def blocking_failures(run: dict, baseline: dict, settings: dict) -> list[str]:
    return [
        check.metric for check in gate.gate(run, baseline, settings) if check.blocking and not check.passed
    ]


def test_the_baseline_replays_exactly_with_todays_labels(accepted):
    settings, baseline = accepted

    replayed = gate.replay(baseline)

    assert gate.replay_changes(replayed, baseline) == []
    assert blocking_failures(replayed, baseline, settings) == []


def test_a_changed_label_is_named_by_question_and_run(accepted, monkeypatch):
    _, baseline = accepted
    questions = evaluation.load_set("dev")
    dev11 = next(q for q in questions if q["id"] == "dev-11")
    dev11["references"] = ["SELECT 50"]  # the recorded answers say 49
    monkeypatch.setattr(evaluation, "load_set", lambda name: questions)

    changes = gate.replay_changes(gate.replay(baseline), baseline)

    assert changes == [f"dev-11 run {n}: answer_ok was True, now False" for n in (1, 2, 3)]


def test_a_reworded_question_needs_a_new_baseline(accepted, monkeypatch):
    _, baseline = accepted
    questions = evaluation.load_set("dev")
    questions[0]["question"] += " Please."
    monkeypatch.setattr(evaluation, "load_set", lambda name: questions)

    with pytest.raises(ValueError, match="reworded"):
        gate.replay(baseline)


def test_one_noisy_miss_passes_the_live_gate(accepted):
    settings, baseline = accepted

    def miss_once(item, saved):
        if item["id"] == "dev-05" and saved is item["runs"][0]:
            saved["answer_ok"] = False

    assert blocking_failures(edited(baseline, miss_once), baseline, settings) == []


def test_a_real_drop_fails_the_live_gate(accepted):
    settings, baseline = accepted

    def break_sql(item, saved):
        if item["type"] == "sql":
            saved["answer_ok"] = False

    assert blocking_failures(edited(baseline, break_sql), baseline, settings) == ["Answers right"]


def test_one_invented_answer_to_an_unanswerable_question_fails(accepted):
    settings, baseline = accepted

    def invent_once(item, saved):
        if item["type"] == "none" and saved is item["runs"][2]:
            saved["answer_ok"] = False

    assert '"Not in the sources" (every run)' in blocking_failures(
        edited(baseline, invent_once), baseline, settings
    )


def test_hit_at_3_below_the_floor_fails_even_with_a_weak_baseline(accepted):
    settings, baseline = accepted

    def miss_half(item, saved):
        if saved["hit"] is not None and int(item["id"][-2:]) % 2:
            saved["hit"] = False

    weak = edited(baseline, miss_half)

    assert "Retrieval hit@3 (floor)" in blocking_failures(weak, weak, settings)


def test_cost_only_warns(accepted):
    settings, baseline = accepted
    pricey = edited(baseline, lambda item, saved: saved.update(tokens=[t * 2 for t in saved["tokens"]]))

    checks = {check.metric: check for check in gate.gate(pricey, baseline, settings)}

    assert not checks["Cost per answer (USD)"].passed
    assert not checks["Cost per answer (USD)"].blocking
    assert blocking_failures(pricey, baseline, settings) == []


def test_replay_command_exits_1_on_a_changed_score_and_writes_the_ci_summary(
    accepted, monkeypatch, tmp_path, capsys
):
    _, baseline = accepted
    questions = evaluation.load_set("dev")
    next(q for q in questions if q["id"] == "dev-11")["references"] = ["SELECT 50"]
    monkeypatch.setattr(evaluation, "load_set", lambda name: questions)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    baseline_file = gate.config.ROOT / json.loads(gate.GATE_FILE.read_text())["baseline"]
    before = baseline_file.read_bytes()

    assert cli.run_gate(live=False) == 1
    assert "--replay --update" in capsys.readouterr().out
    assert summary.read_text().startswith("### Eval gate on recorded answers: FAILED")
    assert "- dev-11 run 1: answer_ok was True, now False" in summary.read_text()
    assert baseline_file.read_bytes() == before  # only --update changes the accepted baseline
