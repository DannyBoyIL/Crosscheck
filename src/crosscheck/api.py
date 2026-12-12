"""The HTTP API, and the built UI (web/dist) when it exists.

POST /api/ask answers one question and returns how it got there: the route, the document sections it
read, and the SQL it ran with the rows that came back. The UI shows all of it.
"""

import logging
import time
from typing import Annotated, Literal

import openai
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from crosscheck import agent, config, database, demo

app = FastAPI(title="Crosscheck")
log = logging.getLogger("uvicorn.error")  # uvicorn prints this one; docker compose logs shows it


def _has_key() -> bool:
    try:
        config.resolve_api_key()
    except RuntimeError:
        return False
    return True


DEMO = demo.Settings.from_env()
policy = demo.Policy(DEMO, live_enabled=_has_key())
RECORDED = demo.load_recorded() if DEMO.enabled else {}

QUESTION_MAX = 300

# One question per route, each routed as labeled and answered right in every gpt-6-luna eval run
# (eval/questions/dev.json). Many "both" questions are answered from a view alone, which is also right.
EXAMPLES = [
    {"route": "docs", "question": "What support options are available for Team plan customers?"},
    {"route": "sql", "question": "How many active subscriptions do we currently have?"},
    {"route": "both", "question": "Did support meet its quarterly satisfaction goal in Q2 2026?"},
    {"route": "none", "question": "What is the name of the Nimbus Analytics CEO?"},
]


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=QUESTION_MAX)


class Source(BaseModel):
    file: str
    section: str
    text: str


class SqlResult(BaseModel):
    query: str
    columns: list[str]
    rows: list[list[str | int | float | None]]
    error: str | None


class AskResponse(BaseModel):
    question: str
    answer: str
    answerable: bool
    route: Literal["docs", "sql", "both"]
    missing_from_db: list[str] = Field(description="terms the router looked up in the documents first")
    sources: list[Source]
    sql: SqlResult | None
    seconds: float
    recorded: bool = Field(default=False, description="a replayed example answer, not a live call")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/examples")
def examples() -> list[dict[str, str]]:
    return EXAMPLES


@app.get("/api/demo")
def demo_settings() -> dict:
    """What the page needs to know: whether typed questions need an access code, and where to ask."""
    return {
        "demo": DEMO.enabled,
        "live_enabled": policy.live_enabled,
        "request_access_url": DEMO.request_access_url,
    }


def visitor(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if DEMO.trust_proxy and forwarded:
        return forwarded.split(",")[-1].strip()  # the entry Caddy added; earlier ones can be forged
    return request.client.host if request.client else "unknown"


@app.post("/api/ask")
def ask(
    body: AskRequest,
    request: Request,
    access_code: Annotated[str | None, Header(alias="x-access-code")] = None,
) -> AskResponse:
    # A plain def: FastAPI runs it in a worker thread, so a slow answer doesn't block other requests.
    question = body.question.strip()
    if DEMO.enabled:
        try:
            policy.check_rate(visitor(request))
            if question in RECORDED:
                return AskResponse(**{**RECORDED[question], "recorded": True})
            by = policy.allow_live(access_code)
        except demo.DemoError as error:
            raise HTTPException(error.status, error.message) from error
        log.info("live-question by=%s", by)
    start = time.perf_counter()
    try:
        database.ensure(config.DB_PATH)
        state = agent.ask(question)
    except RuntimeError as error:  # no API key
        raise HTTPException(503, str(error)) from error
    except openai.APIError as error:
        raise HTTPException(
            502, "The language model is unavailable right now. Try again in a minute."
        ) from error
    result = state.get("sql")
    sql = None
    if result:
        rows = [list(row) for row in result["rows"]]
        sql = SqlResult(query=result["sql"], columns=result["columns"], rows=rows, error=result["error"])
    return AskResponse(
        question=question,
        answer=state["answer"],
        answerable=state["answerable"],
        route=state["route"].tool,
        missing_from_db=state["route"].missing_from_db,
        sources=state.get("sources", []),
        sql=sql,
        seconds=round(time.perf_counter() - start, 1),
    )


# Last, so /api and /health win. html=True serves index.html at "/".
if config.WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=config.WEB_DIST, html=True), name="web")
