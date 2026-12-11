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
WEB_DIST = ROOT / "web" / "dist"  # the built UI (npm run build in web/), served by the API

TODAY = "2026-10-30"  # the date the capstone's part 8 results were measured on

# gpt-6-luna since phase 2: on the held-out set 100% vs gpt-4o-mini's 94%, at 30% less per answer
# (docs/DECISIONS.md). gpt-4o-mini was the capstone's model, used in phase 1 for the parity check.
LLM_MODEL = os.getenv("CROSSCHECK_LLM_MODEL", "gpt-6-luna")
EMBED_MODEL = os.getenv("CROSSCHECK_EMBED_MODEL", "text-embedding-3-small")
# Reasoning models reject temperature 0 ("only the default (1) value is supported"). Add a model
# here when OpenAI refuses it; its answers then vary more from run to run.
DEFAULT_TEMPERATURE_ONLY = {"gpt-6.2-sol"}


def resolve_api_key() -> tuple[str, str]:
    """The key and where it came from. The project's .env wins over the shell (same rule as Tally)."""
    from_file = dotenv_values(ROOT / ".env").get("OPENAI_API_KEY")
    if from_file:
        return from_file, ".env"
    if os.getenv("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"], "shell"
    raise RuntimeError("OPENAI_API_KEY is not set: copy .env.example to .env and fill it in")


@cache
def token_counter():
    """Counts the tokens of every LLM and embedding call, for the eval's cost column."""
    from llama_index.core.callbacks import TokenCountingHandler

    return TokenCountingHandler()


def _callbacks():
    from llama_index.core.callbacks import CallbackManager

    return CallbackManager([token_counter()])


@cache
def get_llm():
    from llama_index.core.llms import LLMMetadata
    from llama_index.llms.openai import OpenAI

    class OpenAIAnyModel(OpenAI):
        """LlamaIndex's OpenAI class refuses model names it doesn't list yet (gpt-6.2-sol in 0.9.1,
        the newest release). For those, describe the model ourselves instead of failing."""

        @property
        def metadata(self) -> LLMMetadata:
            try:
                return super().metadata
            except ValueError:
                return LLMMetadata(
                    context_window=200_000,
                    num_output=-1,
                    is_chat_model=True,
                    is_function_calling_model=True,
                    model_name=self.model,
                )

    return OpenAIAnyModel(
        model=LLM_MODEL,
        temperature=1.0 if LLM_MODEL in DEFAULT_TEMPERATURE_ONLY else 0.0,
        api_key=resolve_api_key()[0],
        callback_manager=_callbacks(),
    )


@cache
def get_embed_model():
    from llama_index.embeddings.openai import OpenAIEmbedding

    return OpenAIEmbedding(model=EMBED_MODEL, api_key=resolve_api_key()[0], callback_manager=_callbacks())
