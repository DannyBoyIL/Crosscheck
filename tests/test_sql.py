import sqlite3

import pytest

from crosscheck import sql


@pytest.mark.parametrize(
    "query",
    ["SELECT 1", "select * from plans;", "WITH x AS (SELECT 1) SELECT * FROM x", "-- note\nSELECT 1"],
)
def test_single_select_is_allowed(query):
    assert sql.is_single_select(query)


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM plans",
        "SELECT 1; DROP TABLE plans",
        "UPDATE plans SET name = 'x'",
        "/* SELECT */ DROP TABLE plans",
        "ATTACH DATABASE 'x.db' AS x",
    ],
)
def test_anything_else_is_rejected_before_it_runs(query):
    assert not sql.is_single_select(query)
    with pytest.raises(ValueError):
        sql.execute(query)


def test_the_connection_itself_refuses_writes():
    """The real lock: even a write that got past the string check cannot change the database."""
    with sql.connect_read_only() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO clock VALUES ('2030-01-01')")


def test_execute_caps_the_rows():
    columns, rows = sql.execute("SELECT ticket_id FROM tickets")

    assert columns == ["ticket_id"]
    assert len(rows) == sql.MAX_ROWS


def test_schema_includes_views_and_their_comments():
    schema = sql.get_schema(sample_rows=False)

    assert "CREATE VIEW ticket_sla" in schema
    assert "support_sla 6" in schema


def test_format_context_shows_a_failed_query():
    text = sql.format_context({"sql": "SELECT x", "columns": [], "rows": [], "error": "no such column: x"})

    assert "The query failed: no such column: x" in text
