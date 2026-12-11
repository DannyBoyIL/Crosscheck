# Crosscheck (Python · FastAPI · LlamaIndex · LangGraph · OpenAI)

RAG + SQL that shows its work. Crosscheck answers a support team's questions from the company's
policy documents, its database, or both: "how many Business P1 tickets missed the response target?"
takes the target from the SLA document and the count from the database. Every answer comes with its
route, the document sections it cites, and the SQL it ran. Its quality is checked against hand-labeled
ground truth in CI.

> Status: phase 1, the core pipeline runs from the command line. Evaluation, API and demo are being built.

## Tech Stack

- Python 3.12, uv
- LlamaIndex (sentence-window retrieval), LangGraph (the router), OpenAI (gpt-6-luna, text-embedding-3-small)
- SQLite, opened read-only
- FastAPI
- pytest, Ruff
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

# 6. Start the API
uv run uvicorn crosscheck.api:app --reload
```

## Project Structure

```
data/docs/            the demo company's policy documents (PDF-export text)
src/crosscheck/
  agent.py            LangGraph router: docs, sql, or docs then sql
  docs.py             cleaning, sentence-window index, retrieval
  sql.py              text-to-SQL on a read-only connection
  database.py         the seeded demo database and its business-rule views
  scoring.py          answer vs reference query
  cli.py              `crosscheck ask`
  api.py              FastAPI app
eval/
  parity_questions.json   questions with hand-written reference queries
  parity.py               phase 1 check against the capstone's results (live)
tests/                pytest tests, no API calls
```

## Running Tests

```bash
uv run pytest
uv run ruff format --check
uv run ruff check
```

The tests never call OpenAI: the graph is tested with a fake LLM, and each business-rule view is
checked against a hand-written query on the raw tables.

## CI/CD

GitHub Actions runs format check, lint and tests on every push to `main` and on every pull request.

The reasoning behind each design choice, and what would change it: [docs/DECISIONS.md](docs/DECISIONS.md).
