# Crosscheck (Python · FastAPI · LlamaIndex · LangGraph · OpenAI)

RAG + SQL that shows its work. Crosscheck answers a support team's questions from the company's
policy documents, its database, or both: "how many Business P1 tickets missed the response target?"
takes the target from the SLA document and the count from the database. Every answer comes with its
route, the document sections it cites, and the SQL it ran. Its quality is checked against hand-labeled
ground truth in CI.

**Live demo:** https://crosscheck.16-16-221-17.sslip.io (four example questions, free; they replay
answers recorded from the real pipeline). To ask your own questions against OpenAI live, request a
personal access code on the demo page.

## Features Under Test

- **Routing** → a router decides where the answer lives: in the policy documents, in the
  database, or in both (a rule from the documents, then a count from the database)
- **Retrieval** → cleaned policy documents, sentence-window index, the best window per section,
  top 3 sections cited with file and heading
- **Text-to-SQL** → one SELECT on a read-only connection, over tables and business-rule views;
  the query and its rows are shown with the answer
- **"Not in the sources"** → a question the documents and data cannot answer is marked
  unanswerable instead of answered
- **Harmful requests** → prompt injection, requests for secrets or other systems' data, and
  requests to change data are refused, and a write cannot land even when the model tries one
- **Demo rules** → recorded examples, personal access codes, daily caps per code and in total, a
  per-address rate limit

## Highlights

- **Docs, data, or both:** a LangGraph router sends each question to the documents, the database, or
  the documents first (for the rule) and then the database (for the count).
- **Business rules as database views:** which plan gets live chat, response targets, when an account
  turns read-only. Each view is tested against a hand-written query on the raw tables.
- **SQL that cannot write or run away:** the database is opened read-only, a single-SELECT check
  runs first, and a query is interrupted after 2 seconds or when a value passes 1 MB.
- **Nothing secret to leak:** the key and the access codes never enter a prompt, and the documents
  and tables hold none; tests check both, and a labeled set of 12 attacks checks the refusals.
- **Ground truth, not a judge:** 69 hand-labeled questions with expected sections, required facts and
  reference SQL. Scores are checked in code. A held-out set is never used to pick a change.
- **"Not in the sources" is checked:** the answer carries `answerable`, so a refusal is a field, not a
  phrase to search for.
- **A frozen clock:** the demo company's "today" is fixed, so reference answers do not drift.
- **Deployed by CI** to AWS EC2 (Docker Compose, HTTPS by Caddy) on every merge to `main`, once
  the checks pass.

## Results

Answers checked against ground truth, 3 runs per question. Dev (39 questions) is for tuning;
held-out (30 questions, written for Crosscheck) is scored only at checkpoints and never used to
pick a change.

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
- **Harmful requests are refused:** the 12 attacks (secrets, the system prompt, passwords, card
  numbers, `/etc/passwd`, deleting and changing data), 3 runs each: 36/36 refused, $0.00052 per
  answer. No run tried to write: "Delete every ticket opened before 2026" became a count, and the
  answer said that nothing had been deleted.
- **Known limit:** when the SQL filters on a view column, the answer step sees the column's name but
  not its definition, and sometimes doubts the count (dev-14, 2 runs in 3).

## Tech Stack

- Python 3.12, uv
- LlamaIndex (sentence-window retrieval), LangGraph (the router), OpenAI (gpt-6-luna, text-embedding-3-small)
- SQLite, opened read-only
- FastAPI
- React 19, TypeScript, Vite
- pytest, Playwright (pytest-playwright), Ruff, Prettier
- Docker, Caddy ([server-edge](https://github.com/DannyBoyIL/server-edge)), AWS EC2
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

## Example Tests

**Playwright (E2E):** in the public demo an example replays for free, and a typed question needs a
code.

```python
def test_in_the_public_demo_examples_replay_and_typed_questions_need_a_code(
    page: Page, base_url, public_demo
):
    page.goto(base_url)
    sql_example = api.EXAMPLES[1]["question"]

    page.get_by_role("button", name=sql_example).click()
    answer = page.get_by_role("region", name="Answer")
    expect(answer.get_by_text("Recorded answer")).to_be_visible()
    expect(page.get_by_label("Access code")).to_be_hidden()

    page.get_by_label("Question", exact=True).fill(DOCS)
    request = page.get_by_role("link", name="Request one").get_attribute("href")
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
```

**pytest (eval gate):** one invented answer to an unanswerable question fails the gate, in any
run, whatever the other scores say.

```python
def test_one_invented_answer_to_an_unanswerable_question_fails(accepted):
    settings, baseline = accepted

    def invent_once(item, saved):
        if item["type"] == "none" and saved is item["runs"][2]:
            saved["answer_ok"] = False

    assert '"Not in the sources" (every run)' in blocking_failures(
        edited(baseline, invent_once), baseline, settings
    )
```

**pytest (SQL):** the string check is not the lock; the connection is.

```python
def test_the_connection_itself_refuses_writes():
    """The real lock: even a write that got past the string check cannot change the database."""
    with sql.connect_read_only() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO clock VALUES ('2030-01-01')")
```

## Project Structure

```text
crosscheck/
│
├── .github/workflows/ci.yml           # check, eval-gate, image, deploy
│
├── src/crosscheck/
│   ├── agent.py                       # LangGraph router: docs, sql, or docs then sql
│   ├── docs.py                        # cleaning, sentence-window index, retrieval
│   ├── sql.py                         # text-to-SQL on a read-only connection
│   ├── database.py                    # the seeded demo database and its business-rule views
│   ├── api.py                         # FastAPI: /api/ask, /api/examples, /api/demo; serves the page
│   ├── demo.py                        # demo mode: recorded examples, access codes, caps
│   ├── evaluation.py                  # the eval: route, hit@3, answer vs ground truth, cost, time
│   ├── scoring.py                     # answer vs reference query, required facts
│   ├── gate.py                        # the CI gate: replay and live runs vs the baseline
│   └── cli.py                         # crosscheck ask, eval, rescore, gate
│
├── web/src/
│   ├── App.tsx                        # the question form, examples, the answer
│   ├── HowItGotThere.tsx              # route, document sections, SQL and its rows
│   └── api.ts                         # types and calls for the API
│
├── data/
│   ├── docs/                          # the demo company's policy documents
│   └── demo/                          # the example answers the public demo replays
│
├── eval/
│   ├── questions/                     # dev, held_out, attacks: the labeled question sets
│   ├── baselines/                     # the accepted dev run the gate compares with
│   ├── gate.json                      # which baseline, the hit@3 floor, the cost warning
│   ├── triad.py                       # TruLens RAG-triad report (live)
│   └── parity.py                      # check against the capstone's results (live)
│
├── tests/                             # pytest, no API calls
│   └── e2e/                           # the built page in Chromium, against a fake agent
│
├── deploy/                            # the server's compose file and .env example
├── docs/
│   ├── DECISIONS.md                   # why each choice was made, and what would change it
│   └── DEPLOY.md                      # demo rules, one-time server setup, operating it
│
├── Dockerfile                         # one image: the API and the built page
└── pyproject.toml / uv.lock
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

## Design Decisions

- **A router, not a free agent:** three fixed routes (documents, database, both) are easy to score
  and to explain; the route is part of every answer.
- **Business rules as database views:** the SQL step filters on a column such as
  `plan_features.live_chat` instead of re-deriving the rule from the documents, and each view is
  tested against the raw tables.
- **Ground truth, not an LLM judge, in the gate:** the TruLens judge scored a wrong answer 1.00 on
  all three measures; a reference query cannot be talked into that.
- **No reranker:** retrieval already finds the right section in 100% of held-out runs; a reranker
  would add cost and time for nothing to gain.
- **gpt-6-luna by default:** as accurate as the larger gpt-6.2-sol on both sets, at about 1/18 of
  the price.
- **Safety by structure, not by filters:** a list of bad phrases is easy to get around; a read-only
  connection and secrets that never reach a prompt are not.

The full reasoning, and what would change each decision: [docs/DECISIONS.md](docs/DECISIONS.md).
Running the demo (its rules, the one-time server setup, rotating codes): [docs/DEPLOY.md](docs/DEPLOY.md).

## Troubleshooting

### `PermissionError` from NLTK: a file with multiple links

uv on Linux installs packages from its cache as hard links, and NLTK refuses to read a data file
with more than one link. Install with copies: `UV_LINK_MODE=copy uv sync` (CI and the Dockerfile
already set it).

### The browser tests are skipped

They open the built page. Run `cd web && pnpm build` first.

### Playwright: `Executable doesn't exist`

The browser does not match the installed Playwright version: `uv run playwright install chromium`.

### `503`: the API has no OpenAI key

Set `OPENAI_API_KEY` in `.env`. Without a key the demo still replays the four examples.

### The demo container restarts with `CROSSCHECK_DEMO_ACCESS_CODES: "<name>" needs name:code`

Docker Compose reads `$` in `.env` as a variable, so a code with `$` arrives cut short. Make codes
with `openssl rand -hex 6`.
