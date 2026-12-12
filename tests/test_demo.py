"""Demo mode: recorded examples for anyone, live questions only with a code and under the caps."""

import pytest
from fastapi.testclient import TestClient

from crosscheck import agent, api, demo
from crosscheck.agent import Route

CODES = "dana:dana-code-1,recruiter:recruiter-code-2"


def policy(**overrides) -> demo.Policy:
    settings = demo.Settings(enabled=True, codes=tuple(demo.parse_access_codes(CODES)), **overrides)
    return demo.Policy(settings, live_enabled=True, today=lambda: "2026-12-11")


def test_access_codes_parse_into_names_and_codes():
    assert demo.parse_access_codes(" dana:abcdef , ,acme:123456") == [
        demo.AccessCode("dana", "abcdef"),
        demo.AccessCode("acme", "123456"),
    ]
    assert demo.parse_access_codes(None) == []


@pytest.mark.parametrize("value", ["dana", "dana:short", ":abcdefgh"])
def test_a_malformed_code_stops_startup_without_echoing_it(value):
    with pytest.raises(ValueError) as error:
        demo.parse_access_codes(value)
    assert "short" not in str(error.value) and "abcdefgh" not in str(error.value)


def test_a_live_question_needs_a_valid_code():
    rules = policy()

    with pytest.raises(demo.DemoError, match="needs an access code") as missing:
        rules.allow_live(None)
    with pytest.raises(demo.DemoError, match="isn't valid"):
        rules.allow_live("guess-me")

    assert missing.value.status == 403
    assert rules.allow_live("recruiter-code-2") == "recruiter"


def test_each_code_has_its_own_daily_cap():
    rules = policy(per_code_daily_cap=2)
    rules.allow_live("dana-code-1")
    rules.allow_live("dana-code-1")

    with pytest.raises(demo.DemoError, match="used up") as error:
        rules.allow_live("dana-code-1")

    assert error.value.status == 429
    assert rules.allow_live("recruiter-code-2") == "recruiter"


def test_the_total_cap_holds_across_codes_and_resets_the_next_day():
    day = ["2026-12-11"]
    settings = demo.Settings(enabled=True, codes=tuple(demo.parse_access_codes(CODES)), daily_cap=2)
    rules = demo.Policy(settings, live_enabled=True, today=lambda: day[0])
    rules.allow_live("dana-code-1")
    rules.allow_live("recruiter-code-2")

    with pytest.raises(demo.DemoError, match="used up"):
        rules.allow_live("dana-code-1")

    day[0] = "2026-12-12"
    assert rules.allow_live("dana-code-1") == "dana"


def test_without_a_key_only_the_examples_work():
    rules = demo.Policy(demo.Settings(enabled=True), live_enabled=False)

    with pytest.raises(demo.DemoError, match="turned off"):
        rules.allow_live("dana-code-1")


def test_one_address_gets_a_limited_number_of_questions_a_minute():
    now = [0.0]
    rules = demo.Policy(demo.Settings(enabled=True, requests_per_minute=2), True, clock=lambda: now[0])
    rules.check_rate("1.2.3.4")
    rules.check_rate("1.2.3.4")

    with pytest.raises(demo.DemoError, match="Too many") as error:
        rules.check_rate("1.2.3.4")
    rules.check_rate("5.6.7.8")
    now[0] = 60.0
    rules.check_rate("1.2.3.4")

    assert error.value.status == 429


def test_the_recorded_answers_cover_exactly_the_examples():
    recorded = demo.load_recorded()

    assert set(recorded) == {example["question"] for example in api.EXAMPLES}
    for example in api.EXAMPLES:
        answer = api.AskResponse(**recorded[example["question"]])
        if example["route"] == "none":
            assert not answer.answerable
        else:
            assert answer.answerable and answer.route == example["route"]


@pytest.fixture
def demo_api(monkeypatch):
    """The API as deployed: demo on, two codes, behind a proxy; the agent counts its calls."""
    settings = demo.Settings(enabled=True, codes=tuple(demo.parse_access_codes(CODES)), trust_proxy=True)
    monkeypatch.setattr(api, "DEMO", settings)
    monkeypatch.setattr(api, "policy", demo.Policy(settings, live_enabled=True))
    monkeypatch.setattr(api, "RECORDED", demo.load_recorded())
    calls = []

    def fake_ask(question):
        calls.append(question)
        return {"route": Route(needs_data=False), "sources": [], "answer": "Live.", "answerable": True}

    monkeypatch.setattr(agent, "ask", fake_ask)
    return TestClient(api.app), calls


def test_an_example_replays_without_a_code_or_a_model_call(demo_api):
    client, calls = demo_api

    response = client.post("/api/ask", json={"question": api.EXAMPLES[1]["question"]})

    assert response.status_code == 200
    assert response.json()["recorded"] is True
    assert response.json()["answer"] == demo.load_recorded()[api.EXAMPLES[1]["question"]]["answer"]
    assert calls == []


def test_a_typed_question_is_refused_without_a_code_and_answered_with_one(demo_api):
    client, calls = demo_api
    question = {"question": "How many tickets are open?"}

    refused = client.post("/api/ask", json=question)
    answered = client.post("/api/ask", json=question, headers={"X-Access-Code": "dana-code-1"})

    assert refused.status_code == 403
    assert "access code" in refused.json()["detail"]
    assert answered.status_code == 200
    assert answered.json()["recorded"] is False
    assert calls == ["How many tickets are open?"]


def test_the_rate_limit_counts_the_address_caddy_saw(demo_api, monkeypatch):
    client, _ = demo_api
    settings = demo.Settings(enabled=True, requests_per_minute=1, trust_proxy=True)
    monkeypatch.setattr(api, "DEMO", settings)
    monkeypatch.setattr(api, "policy", demo.Policy(settings, live_enabled=True))
    example = {"question": api.EXAMPLES[0]["question"]}

    first = client.post("/api/ask", json=example, headers={"X-Forwarded-For": "6.6.6.6, 1.1.1.1"})
    forged = client.post("/api/ask", json=example, headers={"X-Forwarded-For": "7.7.7.7, 1.1.1.1"})
    other = client.post("/api/ask", json=example, headers={"X-Forwarded-For": "2.2.2.2"})

    assert (first.status_code, forged.status_code, other.status_code) == (200, 429, 200)


def test_the_page_learns_whether_it_needs_a_code(demo_api):
    client, _ = demo_api

    assert client.get("/api/demo").json() == {"demo": True, "live_enabled": True, "request_access_url": None}
