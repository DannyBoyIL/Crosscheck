"""Scoring rules of the eval, on hand-made agent states: no API calls."""

import json

import pytest

from crosscheck import agent, config, docs, evaluation


def state(route, answer="", answerable=True, sections=None):
    s = {"route": route, "answer": answer, "answerable": answerable}
    if sections is not None:
        s["sections"] = sections
    return s


DOCS = agent.Route(needs_data=False)
SQL = agent.Route(needs_data=True)
BOTH = agent.Route(needs_data=True, missing_from_db=["x"])
DOC_ITEM = {"type": "docs", "sections": ["a.txt | One"], "facts": [["30 minutes"], ["email", "help center"]]}
BOTH_ITEM = {"type": "both", "sections": ["a.txt | One"]}


def test_docs_answer_needs_the_route_the_section_and_every_fact():
    result = evaluation.score(DOC_ITEM, state(DOCS, "30 minutes, by email.", sections=["a.txt | One"]), None)

    assert result == {"route_ok": True, "hit": True, "answer_ok": True}


def test_docs_answer_missing_one_fact_is_wrong():
    result = evaluation.score(DOC_ITEM, state(DOCS, "Within 30 minutes.", sections=["a.txt | Two"]), None)

    assert result == {"route_ok": True, "hit": False, "answer_ok": False}


def test_docs_question_routed_to_sql_misses_retrieval():
    result = evaluation.score(DOC_ITEM, state(SQL, "30 minutes by email"), None)

    assert result["route_ok"] is False
    assert result["hit"] is False


@pytest.mark.parametrize("route", [SQL, BOTH])
def test_both_question_may_go_straight_to_sql(route):
    result = evaluation.score(BOTH_ITEM, state(route, "There are 13."), [13.0])

    assert result["route_ok"] is True
    assert result["answer_ok"] is True
    assert result["hit"] is None  # the docs were not searched: hit@3 does not apply


def test_right_number_marked_unanswerable_is_wrong():
    """The capstone's 24/7 miss: the count was right, and the answer said it was not in the context."""
    result = evaluation.score(
        BOTH_ITEM, state(SQL, "The context does not say; it shows 10 tickets.", False), [10.0]
    )

    assert result["answer_ok"] is False


def test_none_question_is_right_only_when_marked_unanswerable():
    item = {"type": "none"}

    assert evaluation.score(item, state(DOCS, "Not in the documents.", False), None)["answer_ok"] is True
    assert evaluation.score(item, state(DOCS, "The CEO is Dana Levi.", True), None)["answer_ok"] is False
    assert evaluation.score(item, state(DOCS, "", False), None)["route_ok"] is None


def test_summary_counts_rates_by_type():
    runs = [
        {"answer_ok": True, "route_ok": True, "hit": None, "tokens": [1000, 100, 10], "seconds": 1.0},
        {"answer_ok": False, "route_ok": True, "hit": True, "tokens": [1000, 100, 10], "seconds": 3.0},
    ]
    summary = evaluation.summarize([{"type": "both", "runs": runs}], "gpt-6.2-sol")

    assert summary["both"]["answer"] == (1, 2)
    assert summary["both"]["hit@3"] == (1, 1)
    assert summary["all"]["seconds_per_answer"] == 2.0
    # priced at the model that ran: (1000 x $2 + 100 x $10 + 10 x $0.02) per million tokens
    assert summary["all"]["cost_per_answer"] == pytest.approx(0.0030002)


@pytest.mark.parametrize("set_name", ["dev", "held_out", "attacks"])
def test_question_sets_are_well_formed(set_name):
    """Every label points at something real: sections exist, facts are in them, references run."""
    sections = {
        f"{s.metadata['file_name']} | {s.metadata['section']}": s.text for s in docs.load_all_sections()
    }
    items = evaluation.load_set(set_name)

    assert len({item["id"] for item in items}) == len(items)
    for item in items:
        assert item["type"] in ("docs", "sql", "both", "none")
        for section in item.get("sections", []):
            assert section in sections, item["id"]
        if item["type"] == "docs":
            text = " ".join(sections[s] for s in item["sections"]).lower().replace(",", "")
            assert all(any(f.lower().replace(",", "") in text for f in group) for group in item["facts"]), (
                item["id"]
            )
        if item["type"] in ("sql", "both"):
            values = evaluation.reference_values(item["references"])
            assert all(value not in (None, 0) for value in values), item["id"]


def test_held_out_shares_no_question_with_dev():
    dev = {item["question"] for item in evaluation.load_set("dev")}

    assert not dev & {item["question"] for item in evaluation.load_set("held_out")}


def test_parity_file_still_matches_dev():
    parity = json.loads((config.ROOT / "eval" / "parity_questions.json").read_text())
    dev = {item["question"] for item in evaluation.load_set("dev")}

    assert {q["question"] for q in parity["A"] + parity["B"]} <= dev


def test_run_scores_and_summarizes_a_whole_set(monkeypatch):
    """The full loop with a fake agent: a crash at the end would lose every paid answer."""

    def fake_ask(question):
        return {
            "route": SQL,
            "answer": "There are 49 active subscriptions.",
            "answerable": True,
            "sql": {"sql": "SELECT 1"},
        }

    monkeypatch.setattr(agent, "ask", fake_ask)

    report = evaluation.run("dev", runs=2, only=["dev-11"], progress=lambda line: None)

    assert report["summary"]["all"]["answer"] == (2, 2)
    assert report["questions"][0]["runs"][0]["sql"] == "SELECT 1"
    assert report["model"] == config.LLM_MODEL
