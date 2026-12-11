"""The HTTP API. Phase 0: only a health check, so CI and the deploy have something to hit."""

from fastapi import FastAPI

app = FastAPI(title="Crosscheck")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
