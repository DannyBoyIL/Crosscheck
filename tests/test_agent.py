"""The graph's wiring, with a fake LLM and fake retrieval: no API calls."""

from types import SimpleNamespace

import pytest

from crosscheck import agent, config, docs


class FakeLLM:
    def __init__(self, route):
        self.route = route
        self.prompts = []

    def structured_predict(self, model, prompt, **kwargs):
        return self.route

    def complete(self, prompt):
        self.prompts.append(prompt)
        if prompt.startswith("You write SQLite"):
            return SimpleNamespace(text="SELECT COUNT(*) AS n FROM plans")
        return SimpleNamespace(text="There are 4 plans.")


@pytest.fixture
def fake(monkeypatch):
    def install(route):
        llm = FakeLLM(route)
        monkeypatch.setattr(config, "get_llm", lambda: llm)
        monkeypatch.setattr(docs, "retrieve", lambda question, doc_types: ["section"])
        monkeypatch.setattr(docs, "format_context", lambda node: "[sla.txt | Targets]\nP1: 30 minutes.")
        monkeypatch.setattr(agent, "_graph", None)
        return llm

    return install


@pytest.mark.parametrize(
    ("needs_data", "missing", "tool"),
    [(False, [], "docs"), (False, ["x"], "docs"), (True, [], "sql"), (True, ["escalated"], "both")],
)
def test_route_follows_from_the_two_questions(needs_data, missing, tool):
    assert agent.Route(needs_data=needs_data, missing_from_db=missing).tool == tool


def test_docs_route_never_touches_the_database(fake):
    fake(agent.Route(needs_data=False))

    state = agent.ask("What is the P1 target?")

    assert "sql" not in state
    assert state["contexts"] == ["[sla.txt | Targets]\nP1: 30 minutes."]


def test_sql_route_skips_the_documents(fake):
    fake(agent.Route(needs_data=True))

    state = agent.ask("How many plans are there?")

    assert state["sql"]["rows"] == [(4,)]
    assert len(state["contexts"]) == 1
    assert state["answer"] == "There are 4 plans."


def test_both_route_gives_the_doc_rule_to_the_sql_prompt(fake):
    llm = fake(agent.Route(needs_data=True, missing_from_db=["missed the target"]))

    state = agent.ask("How many P1 tickets missed the target?")

    sql_prompt = next(p for p in llm.prompts if p.startswith("You write SQLite"))
    assert "P1: 30 minutes." in sql_prompt
    assert state["contexts"][0].startswith("[sla.txt")
    assert state["contexts"][1].startswith("SQL query:")
