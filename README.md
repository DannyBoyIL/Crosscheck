# Crosscheck (Python · FastAPI · LlamaIndex · LangGraph · OpenAI)

RAG + SQL that shows its work. Crosscheck answers a support team's questions from the company's
policy documents, its database, or both: "how many Business P1 tickets missed the response target?"
takes the target from the SLA document and the count from the database. Every answer comes with its
route, the document sections it cites, and the SQL it ran. Its quality is checked against hand-labeled
ground truth in CI.

> Status: phase 0, project skeleton. The pipeline, evaluation and demo are being built.

## Tech Stack

- Python 3.12, uv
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

# 3. Start the API
uv run uvicorn crosscheck.api:app --reload

# 4. Check it
curl localhost:8000/health
```

## Project Structure

```
src/crosscheck/   the application package
  api.py          FastAPI app
tests/            pytest tests
```

## Running Tests

```bash
uv run pytest
uv run ruff format --check
uv run ruff check
```

## CI/CD

GitHub Actions runs format check, lint and tests on every push to `main` and on every pull request.
