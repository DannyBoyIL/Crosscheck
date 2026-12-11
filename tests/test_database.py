import json
import sqlite3

import pytest

from crosscheck import config, database
from crosscheck.sql import execute

PARITY = json.loads((config.ROOT / "eval" / "parity_questions.json").read_text())


def counts(path):
    with sqlite3.connect(path) as conn:
        tables = ["plans", "customers", "subscriptions", "invoices", "tickets"]
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}


def test_build_is_deterministic(db_path, tmp_path):
    again = database.create(tmp_path / "again.db")

    assert counts(again) == counts(db_path)
    assert counts(db_path)["customers"] == 60


def test_clock_holds_the_frozen_today():
    assert execute("SELECT today FROM clock")[1] == [(config.TODAY,)]


@pytest.mark.parametrize("item", PARITY["A"], ids=lambda item: item["question"][:50])
def test_view_gives_the_same_answer_as_the_raw_tables(item):
    """The views copy the docs' rules: each must agree with a hand-written raw-table query."""
    reference = execute(item["references"][0])[1][0][0]

    assert execute(item["view_check"])[1][0][0] == reference
