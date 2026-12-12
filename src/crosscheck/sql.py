"""The SQL tool: question -> SQL -> rows, on a connection that cannot write.

    connect_read_only  SQLite opened with mode=ro: the database itself refuses writes
    get_schema         the CREATE statements (with their comments), optionally 3 sample rows per table
    run                the LLM writes one SELECT, we run it; on an SQL error, one retry with the error
    format_context     the SQL and its rows as text, for the answer LLM

Safety, in order of what actually protects you:
    1. The read-only connection. Even a perfect prompt injection cannot write through it.
    2. is_single_select rejects anything but one SELECT/WITH statement before it runs.
       A string check is easy to fool, so it is a seatbelt, not the lock.
    3. Limits on the connection: a query that runs past QUERY_SECONDS is interrupted, and no value
       may grow past MAX_VALUE_BYTES. A read-only SELECT can still be expensive (a recursive CTE
       that never ends, randomblob(10**9)); on a 1 GB server that would take the demo down.
    4. MAX_ROWS: a SELECT * on a big table should not flood the LLM's context.
"""

import re
import sqlite3
import time
from functools import cache
from pathlib import Path

from crosscheck import config

MAX_ROWS = 50
QUERY_SECONDS = 2.0
MAX_VALUE_BYTES = 1_000_000

PROMPT = """You write SQLite queries for a SaaS company's database.

Schema (the comments explain the values):
{schema}

Write ONE SQLite SELECT query that answers the question. Rules:
- Only use tables and columns from the schema.
- Dates are ISO text ('2026-03-01', '2026-03-01 14:05'): compare them as strings or with date().
- Join through customer_id / plan_id; plan names live in plans.name.
- Round averages, ratios and percentages to 2 decimals with ROUND(..., 2): a person reads the result.
- The views (plan_features, subscription_dates, invoice_aging, ticket_sla) already apply the
  company's documented rules. When a view has a column for a condition in the question, filter
  on that column instead of re-deriving the rule from plan names, dates or thresholds.
- Return the columns a person needs to read the answer (names, not only ids), at most {max_rows} rows.
- If the question cannot be answered from this schema, return: SELECT 'not in database' AS note
- Today is {today}: use it for "this month", "last year" and the like, never date('now').
{hint}
Question: {question}
Reply with the SQL only, no explanation, no code fences."""


def connect_read_only(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path or config.DB_PATH}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")  # second lock, in case the file mode is ever changed
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
    deadline = time.monotonic() + QUERY_SECONDS
    conn.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)  # True interrupts
    return conn


@cache
def get_schema(sample_rows: bool = True) -> str:
    with connect_read_only() as conn:
        parts = []
        for name, create in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type IN ('table', 'view')"
        ):
            if sample_rows:
                cursor = conn.execute(f"SELECT * FROM {name} LIMIT 3")
                columns = [c[0] for c in cursor.description]
                rows = "\n".join(f"  {row}" for row in cursor.fetchall())
                create += f";\n-- sample rows {tuple(columns)}:\n{rows}"
            parts.append(create)
    return "\n\n".join(parts)


def is_single_select(sql: str) -> bool:
    body = re.sub(r"--[^\n]*|/\*.*?\*/", "", sql, flags=re.S).strip().rstrip(";").strip()
    return ";" not in body and re.match(r"(?i)^(select|with)\b", body) is not None


def generate_sql(question: str, hint: str = "", error: tuple[str, str] | None = None) -> str:
    hint = f"\nUseful facts from the company's documents:\n{hint}\n" if hint else ""
    prompt = PROMPT.format(
        schema=get_schema(), max_rows=MAX_ROWS, today=config.TODAY, hint=hint, question=question
    )
    if error:
        prompt += (
            f"\n\nYour previous query failed.\nQuery: {error[0]}\nError: {error[1]}\nWrite a corrected query."
        )
    sql = config.get_llm().complete(prompt).text.strip()
    return re.sub(r"^```(?:sql)?\s*|\s*```$", "", sql).strip()


def execute(sql: str, path: Path | None = None) -> tuple[list[str], list[tuple]]:
    if not is_single_select(sql):
        raise ValueError("only a single SELECT statement is allowed")
    with connect_read_only(path) as conn:
        cursor = conn.execute(sql)
        return [c[0] for c in cursor.description], cursor.fetchmany(MAX_ROWS)


def run(question: str, hint: str = "") -> dict:
    """Returns {"sql", "columns", "rows", "error"}; error is None on success."""
    sql = generate_sql(question, hint)
    for attempt in range(2):
        try:
            columns, rows = execute(sql)
            return {"sql": sql, "columns": columns, "rows": rows, "error": None}
        except (sqlite3.Error, ValueError) as error:
            if attempt == 1 or isinstance(error, ValueError):  # never "fix" a blocked write
                return {"sql": sql, "columns": [], "rows": [], "error": str(error)}
            sql = generate_sql(question, hint, error=(sql, str(error)))
    raise AssertionError("unreachable")


def format_context(result: dict) -> str:
    if result["error"]:
        return f"SQL query:\n{result['sql']}\nThe query failed: {result['error']}"
    lines = [" | ".join(result["columns"])] + [" | ".join(map(str, row)) for row in result["rows"]]
    more = f" (first {MAX_ROWS} shown)" if len(result["rows"]) == MAX_ROWS else ""
    return f"SQL query:\n{result['sql']}\nResult, {len(result['rows'])} rows{more}:\n" + "\n".join(lines)
