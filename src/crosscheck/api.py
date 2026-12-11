"""The HTTP API, and the built UI (web/dist) when it exists.

POST /api/ask answers one question and returns how it got there: the route, the document sections it
read, and the SQL it ran with the rows that came back. The UI shows all of it.
"""

import time
from typing import Literal

import openai
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from crosscheck import agent, config, database

app = FastAPI(title="Crosscheck")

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


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/examples")
def examples() -> list[dict[str, str]]:
    return EXAMPLES


@app.post("/api/ask")
def ask(request: AskRequest) -> AskResponse:
    # A plain def: FastAPI runs it in a worker thread, so a slow answer doesn't block other requests.
    question = request.question.strip()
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
