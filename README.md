# Crosscheck (Python · FastAPI · LlamaIndex · LangGraph · OpenAI)

RAG + SQL that shows its work. Crosscheck answers a support team's questions from the company's
policy documents, its database, or both: "how many Business P1 tickets missed the response target?"
takes the target from the SLA document and the count from the database. Every answer comes with its
route, the document sections it cites, and the SQL it ran. Its quality is checked against hand-labeled
ground truth in CI.

> Status: phase 5, deployable: one Docker image, demo rules, CI deploys to the server shared with Tally.

## Highlights

- **Docs, data, or both:** a LangGraph router sends each question to the documents, the database, or
  the documents first (for the rule) and then the database (for the count).
- **Business rules as database views:** which plan gets live chat, response targets, when an account
  turns read-only. Each view is tested against a hand-written query on the raw tables.
- **SQL that cannot write:** the database is opened read-only; a single-SELECT check runs first.
- **Ground truth, not a judge:** 69 hand-labeled questions with expected sections, required facts and
  reference SQL. Scores are checked in code. A held-out set is never used to pick a change.
- **"Not in the sources" is checked:** the answer carries `answerable`, so a refusal is a field, not a
  phrase to search for.
- **A frozen clock:** the demo company's "today" is fixed, so reference answers do not drift.

## Results

Answers checked against ground truth, 3 runs per question. Dev (39 questions) is for tuning;
held-out (30 questions, written for this phase) is scored only at checkpoints.

| | held-out | dev | $ per answer | s per answer |
|---|---|---|---|---|
| gpt-4o-mini, capstone pipeline as ported | 77/90, 86% | 104/117, 89% | 0.00080 | 3.3 |
| gpt-4o-mini, after dev-only fixes | 85/90, 94% | 111/117, 95% | 0.00074 | 3.0 |
| **gpt-6-luna, after dev-only fixes (default)** | **90/90, 100%** | **115/117, 98%** | **0.00053** | 5.1 |
| gpt-6.2-sol, 1 run | 30/30, 100% | 38/39, 97% | 0.0095 | 5.7 |

- **The port matches the capstone:** 27/30 and 19/24 on the capstone's own questions, the same as before.
- **Retrieval needs no reranker:** the right section was among the 3 retrieved in every held-out
  run that searched the documents.
- **A bigger model buys nothing here:** gpt-6.2-sol is as accurate as gpt-6-luna at about 18 times
  the cost per answer.
- **The LLM judge is a report, not the gate.** TruLens's RAG triad (gpt-4o-mini as judge) on one run
  of both sets:
  - It scored a wrong answer perfectly. "How many tickets are outages?": the SQL looked for a
    category that does not exist and answered 0 (P1 *is* the outage priority: 22). Groundedness,
    context relevance and answer relevance: 1.00, 1.00, 1.00.
  - It scored 23 of 68 right answers below 0.67. Most are counts filtered on a view column
    (`public_dashboard_links`) that the judge could not tie to the question's words. The rest are
    correct refusals ("the sources don't say"), which answer relevance always scores near 0.
- **Known limit:** when the SQL filters on a view column, the answer step sees the column's name but
  not its definition, and sometimes doubts the count (dev-14, 2 runs in 3).

## Tech Stack

- Python 3.12, uv
- LlamaIndex (sentence-window retrieval), LangGraph (the router), OpenAI (gpt-6-luna, text-embedding-3-small)
- SQLite, opened read-only
- FastAPI
- React 19, TypeScript, Vite
- pytest, Playwright (pytest-playwright), Ruff, Prettier
- Docker, Caddy (shared with Tally), AWS EC2
- GitHub Actions

## Quick Start

```bash
# 1. Clone repo
git clone git@github.com:DannyBoyIL/Crosscheck.git
cd Crosscheck

# 2. Install dependencies (needs uv: https://docs.astral.sh/uv/)
uv sync

# 3. Add your OpenAI key
cp .env.example .env   # then set OPENAI_API_KEY in .env

# 4. Build the demo database (seeded: the same data every time)
uv run python -m crosscheck.database

# 5. Ask a question (calls the OpenAI API)
uv run crosscheck ask "How many P2 tickets missed their first response target?"

# 6. Score a question set against its ground truth (calls the OpenAI API, about 3 cents per run of dev)
uv run crosscheck eval dev --runs 3

# 7. Build the page (needs Node 24 and pnpm)
cd web && pnpm install && pnpm build && cd ..

# 8. Start the app at http://127.0.0.1:8000 (the API serves the built page)
uv run uvicorn crosscheck.api:app
```

To work on the page with hot reload, keep uvicorn running and start `pnpm dev` in `web/`
(http://127.0.0.1:5173; it forwards `/api` to uvicorn).

## Project Structure

```
data/docs/            the demo company's policy documents (PDF-export text)
src/crosscheck/
  agent.py            LangGraph router: docs, sql, or docs then sql
  docs.py             cleaning, sentence-window index, retrieval
  sql.py              text-to-SQL on a read-only connection
  database.py         the seeded demo database and its business-rule views
  evaluation.py       the eval: route, hit@3, answer vs ground truth; cost and time
  gate.py             the CI gate: replay and live runs against the accepted baseline
  scoring.py          answer vs reference query, required facts
  cli.py              `crosscheck ask`, `eval`, `rescore`
  api.py              POST /api/ask, GET /api/examples, GET /api/demo; serves the built page
  demo.py             demo mode: recorded examples, access codes, daily caps, rate limit
eval/
  questions/              dev.json and held_out.json: the labeled question sets
  baselines/              the accepted dev run the gate compares with
  gate.json               which baseline, the hit@3 floor, the cost warning
  triad.py                TruLens RAG-triad report next to the ground truth (live)
  parity_questions.json   the capstone's questions with hand-written reference queries
  parity.py               phase 1 check against the capstone's results (live)
web/src/
  App.tsx             the question form, examples, the answer
  HowItGotThere.tsx   route, document sections, SQL and its rows
  api.ts              types and calls for the API
data/demo/            the example answers the public demo replays
deploy/               the server's compose file and .env example
Dockerfile            one image: the API and the built page
docs/DEPLOY.md        the demo's rules and the one-time server setup
docs/DECISIONS.md     why each choice was made, and what would change it
tests/                pytest tests, no API calls
  e2e/                the built page in Chromium, against the API with a fake agent
```

## Running Tests

```bash
cd web && pnpm build && cd ..        # the browser tests open web/dist; without it they are skipped
uv run playwright install chromium  # once
uv run pytest
uv run ruff format --check
uv run ruff check
cd web && pnpm format:check
```

The tests never call OpenAI: the API and the page are tested against a fake agent, the graph and the eval loop are tested with a fake LLM, each
business-rule view is checked against a hand-written query on the raw tables, and every label in the
question sets is checked to point at a real section, fact or query result.

The live evaluation and the TruLens report:

```bash
uv run crosscheck eval held_out --runs 3
uv run crosscheck rescore eval/runs/<run>.json             # score a saved run again, no API calls
uv run --group report python eval/triad.py eval/runs/<run>.json
```

## CI/CD

GitHub Actions runs these jobs on every push to `main` and every pull request:

- **check** (free): builds the page, runs format checks, lint and all tests (browser tests included),
  then the eval gate on recorded answers: the accepted baseline's answers scored again with today's
  labels, scorer and database. Any score that changes fails it, named by question and run.
- **eval-gate** (about 8 cents, about 10 minutes): the dev set through the agent, 3 runs per question,
  compared with the baseline. It runs only when a pull request touches something that shapes the
  answer (the agent, retrieval, SQL, the database, the documents, the dev labels, the scorer, the
  locked dependencies), or by hand. A metric may drop by the baseline's own run-to-run spread or one
  question, whichever is larger; an invented answer to an unanswerable question fails in any run,
  and retrieval hit@3 must stay at 90% or more.
- **image**: the production image, built for arm64; on `main` pushed to `ghcr.io/dannyboyil/crosscheck`.
- **deploy** (on `main`, once the others pass): copies `deploy/compose.yml` to the server and restarts
  on the new image. Setup and demo rules: [docs/DEPLOY.md](docs/DEPLOY.md).

The eval gate by hand:

```bash
uv run crosscheck gate --replay            # free
uv run crosscheck gate --replay --update   # accept a deliberate label or scorer change
uv run crosscheck gate --live              # calls OpenAI
```

To accept a new baseline after a deliberate change to the pipeline, run `uv run crosscheck eval dev
--runs 3`, copy the saved run over `eval/baselines/dev-gpt-6-luna.json`, and say why in the pull request.

The reasoning behind each design choice, and what would change it: [docs/DECISIONS.md](docs/DECISIONS.md).
