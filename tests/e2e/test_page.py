"""The built page (web/dist) in a real browser, against the real API with a fake agent: no OpenAI calls.

Build the page first: cd web && pnpm install && pnpm build. Without web/dist these tests are skipped.
"""

import threading
import time
from urllib.parse import parse_qs

import httpx
import openai
import pytest
import uvicorn
from playwright.sync_api import Page, expect

from crosscheck import agent, api, config
from crosscheck.agent import Route

pytestmark = pytest.mark.skipif(not config.WEB_DIST.is_dir(), reason="web/dist not built")

BOTH = "Did support meet its quarterly satisfaction goal in Q2 2026?"
DOCS = "What is the refund window for annual plans?"
NONE = "What is the name of the Nimbus Analytics CEO?"
OUTAGE = "Ask while the model is down"

SLA = {"file": "support_sla.txt", "section": "Satisfaction > Goal", "text": "Quarterly CSAT goal: 4.2."}
REFUNDS = {
    "file": "pricing_policy.txt",
    "section": "Refunds > Annual plans",
    "text": "Refund within 30 days.",
}
SQL = {
    "sql": "SELECT ROUND(AVG(csat), 2) AS avg_csat FROM tickets WHERE closed_at LIKE '2026-0[4-6]%'",
    "columns": ["avg_csat"],
    "rows": [(3.98,)],
    "error": None,
}


def fake_ask(question: str) -> dict:
    time.sleep(0.3)  # long enough to see the loading state
    if question == BOTH:
        return {"route": Route(needs_data=True, missing_from_db=["quarterly satisfaction goal"]), "sql": SQL,
                "sources": [SLA], "answer": "No. The Q2 2026 average was 3.98, below the 4.2 goal.",
                "answerable": True}  # fmt: skip
    if question == DOCS:
        return {"route": Route(needs_data=False), "sources": [REFUNDS],
                "answer": "Annual plans can be refunded within 30 days.", "answerable": True}  # fmt: skip
    if question == OUTAGE:
        raise openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com"))
    return {
        "route": Route(needs_data=False),
        "sources": [],
        "answer": "The sources don't say.",
        "answerable": False,
    }


@pytest.fixture(scope="session")
def base_url():
    """The API and the built page on a free port, in this process, so each test can fake the agent."""
    server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join()


@pytest.fixture(autouse=True)
def fake_agent(monkeypatch):
    monkeypatch.setattr(agent, "ask", fake_ask)


def test_an_example_shows_the_answer_and_how_it_got_there(page: Page, base_url):
    page.goto(base_url)

    page.get_by_role("button", name=BOTH).click()

    expect(page.get_by_role("status")).to_be_visible()
    answer = page.get_by_role("region", name="Answer")
    expect(answer).to_contain_text("No. The Q2 2026 average was 3.98, below the 4.2 goal.")
    expect(answer).to_contain_text("Documents first for the rule, then the database for the count.")
    expect(answer).to_contain_text("Looked up in the documents first: quarterly satisfaction goal")
    expect(answer).to_contain_text("support_sla.txt › Satisfaction > Goal")
    expect(answer.locator("code")).to_have_text(SQL["sql"])
    expect(answer.get_by_role("cell", name="3.98", exact=True)).to_be_visible()
    expect(page.get_by_label("Question", exact=True)).to_have_value(BOTH)


def test_a_typed_docs_question_shows_its_sources_and_no_sql(page: Page, base_url):
    page.goto(base_url)

    page.get_by_label("Question", exact=True).fill(DOCS)
    page.get_by_label("Question", exact=True).press("Enter")

    answer = page.get_by_role("region", name="Answer")
    expect(answer).to_contain_text("Annual plans can be refunded within 30 days.")
    expect(answer).to_contain_text("Documents only")
    page.get_by_text("pricing_policy.txt › Refunds > Annual plans").click()
    expect(answer).to_contain_text("Refund within 30 days.")
    expect(answer).not_to_contain_text("SQL it ran")


def test_an_unanswerable_question_is_marked(page: Page, base_url):
    page.goto(base_url)

    page.get_by_label("Question", exact=True).fill(NONE)
    page.get_by_role("button", name="Ask").click()

    expect(page.get_by_role("region", name="Answer").get_by_text("Not in the sources")).to_be_visible()


def test_a_model_outage_shows_a_readable_error(page: Page, base_url):
    page.goto(base_url)

    page.get_by_label("Question", exact=True).fill(OUTAGE)
    page.get_by_role("button", name="Ask").click()

    expect(page.get_by_role("alert")).to_have_text(
        "The language model is unavailable right now. Try again in a minute."
    )
    expect(page.get_by_role("button", name="Ask")).to_be_enabled()


def test_ask_waits_for_a_real_question(page: Page, base_url):
    page.goto(base_url)
    ask = page.get_by_role("button", name="Ask")

    expect(ask).to_be_disabled()
    page.get_by_label("Question", exact=True).fill("hi")
    expect(ask).to_be_disabled()
    page.get_by_label("Question", exact=True).fill("Why?!")
    expect(ask).to_be_enabled()
    expect(page.get_by_text(f"5/{api.QUESTION_MAX}")).to_be_visible()


@pytest.fixture
def public_demo(monkeypatch):
    """The page as deployed: examples replay recordings, typed questions need a code."""
    from crosscheck import demo

    settings = demo.Settings(
        enabled=True,
        codes=tuple(demo.parse_access_codes("dana:dana-code-1")),
        request_access_url="mailto:owner@example.com",
    )
    monkeypatch.setattr(api, "DEMO", settings)
    monkeypatch.setattr(api, "policy", demo.Policy(settings, live_enabled=True))
    monkeypatch.setattr(api, "RECORDED", demo.load_recorded())


def test_in_the_public_demo_examples_replay_and_typed_questions_need_a_code(
    page: Page, base_url, public_demo
):
    page.goto(base_url)
    sql_example = api.EXAMPLES[1]["question"]
    # Before anything is typed, the page already says how to get a code.
    expect(page.get_by_role("link", name="Request an access code")).to_be_visible()

    page.get_by_role("button", name=sql_example).click()
    answer = page.get_by_role("region", name="Answer")
    expect(answer.get_by_text("Recorded answer")).to_be_visible()
    expect(page.get_by_label("Access code")).to_be_hidden()

    page.get_by_label("Question", exact=True).fill(DOCS)
    request = page.get_by_role("link", name="Request one").get_attribute("href")
    expect(page.get_by_role("link", name="Request an access code")).to_be_hidden()  # one link at a time
    to, _, query = request.partition("?")
    assert to == "mailto:owner@example.com"
    assert parse_qs(query)["subject"] == ["Crosscheck demo: access code request"]
    assert "What I'd like to try:" in parse_qs(query)["body"][0]
    page.get_by_role("button", name="Ask").click()
    expect(page.get_by_role("alert")).to_contain_text("needs an access code")

    page.get_by_label("Access code").fill("dana-code-1")
    page.get_by_role("button", name="Ask").click()
    expect(answer).to_contain_text("Annual plans can be refunded within 30 days.")
    expect(answer.get_by_text("Recorded answer")).to_be_hidden()
