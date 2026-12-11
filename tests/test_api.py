"""The API with a fake agent: the contract the UI relies on, without calling OpenAI."""

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

from crosscheck import agent, api
from crosscheck.agent import Route

client = TestClient(api.app)

SOURCE = {"file": "support_sla.txt", "section": "Response targets", "text": "P1: 1 hour, 24/7."}


def fake_state(route: Route, sql: dict | None = None) -> dict:
    state = {
        "route": route,
        "answer": "Eleven P1 tickets missed it.",
        "answerable": True,
        "sources": [SOURCE],
    }
    if sql:
        state["sql"] = sql
    return state


def test_health_returns_ok():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_examples_cover_every_route():
    routes = [example["route"] for example in client.get("/api/examples").json()]

    assert sorted(routes) == ["both", "docs", "none", "sql"]


def test_ask_returns_the_answer_and_how_it_got_there(monkeypatch):
    result = {
        "sql": "SELECT COUNT(*) AS missed FROM ticket_sla",
        "columns": ["missed"],
        "rows": [(11,)],
        "error": None,
    }
    monkeypatch.setattr(
        agent, "ask", lambda q: fake_state(Route(needs_data=True, missing_from_db=["P1"]), result)
    )

    response = client.post("/api/ask", json={"question": "  How many P1 tickets missed the target?  "})

    assert response.status_code == 200
    body = response.json()
    assert body["question"] == "How many P1 tickets missed the target?"
    assert body["answer"] == "Eleven P1 tickets missed it."
    assert body["answerable"] is True
    assert body["route"] == "both"
    assert body["missing_from_db"] == ["P1"]
    assert body["sources"] == [SOURCE]
    assert body["sql"] == {"query": result["sql"], "columns": ["missed"], "rows": [[11]], "error": None}
    assert body["seconds"] >= 0


def test_a_docs_answer_has_no_sql(monkeypatch):
    monkeypatch.setattr(agent, "ask", lambda q: fake_state(Route(needs_data=False)))

    body = client.post("/api/ask", json={"question": "What is the P1 response target?"}).json()

    assert body["route"] == "docs"
    assert body["sql"] is None


@pytest.mark.parametrize("question", ["", "hi", "x" * (api.QUESTION_MAX + 1)])
def test_question_length_is_checked_before_any_model_call(monkeypatch, question):
    monkeypatch.setattr(agent, "ask", lambda q: pytest.fail("the agent must not run"))

    assert client.post("/api/ask", json={"question": question}).status_code == 422


def test_a_model_outage_is_a_502_with_a_readable_message(monkeypatch):
    def outage(question):
        raise openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com"))

    monkeypatch.setattr(agent, "ask", outage)

    response = client.post("/api/ask", json={"question": "How many tickets are open?"})

    assert response.status_code == 502
    assert "unavailable" in response.json()["detail"]


def test_a_missing_key_is_a_503(monkeypatch):
    def no_key(question):
        raise RuntimeError("OPENAI_API_KEY is not set")

    monkeypatch.setattr(agent, "ask", no_key)

    assert client.post("/api/ask", json={"question": "How many tickets are open?"}).status_code == 503
