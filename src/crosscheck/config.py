"""Paths, the frozen clock, the models, and the API key.

The demo company's "today" is frozen (TODAY). The database generator, the business-rule
views, the SQL prompt and the reference queries all read the same date, so a question
like "how many accounts are suspended right now?" has one right answer that does not
drift from day to day. The capstone used date('now'), and its reference answers changed
between runs a week apart.
"""

import os
from functools import cache
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DOCS_DIR = DATA_DIR / "docs"
VAR_DIR = ROOT / "var"  # generated, gitignored: the database and the vector index
DB_PATH = Path(os.getenv("CROSSCHECK_DB", VAR_DIR / "nimbus.db"))
INDEX_DIR = VAR_DIR / "index"

TODAY = "2026-10-30"  # the date the capstone's part 8 results were measured on

LLM_MODEL = os.getenv("CROSSCHECK_LLM_MODEL", "gpt-4o-mini")  # the capstone's model, for parity
EMBED_MODEL = os.getenv("CROSSCHECK_EMBED_MODEL", "text-embedding-3-small")


def resolve_api_key() -> tuple[str, str]:
    """The key and where it came from. The project's .env wins over the shell (same rule as Tally)."""
    from_file = dotenv_values(ROOT / ".env").get("OPENAI_API_KEY")
    if from_file:
        return from_file, ".env"
    if os.getenv("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"], "shell"
    raise RuntimeError("OPENAI_API_KEY is not set: copy .env.example to .env and fill it in")


@cache
def get_llm():
    from llama_index.llms.openai import OpenAI

    return OpenAI(model=LLM_MODEL, temperature=0, api_key=resolve_api_key()[0])


@cache
def get_embed_model():
    from llama_index.embeddings.openai import OpenAIEmbedding

    return OpenAIEmbedding(model=EMBED_MODEL, api_key=resolve_api_key()[0])
