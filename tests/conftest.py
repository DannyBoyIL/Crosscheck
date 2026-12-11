import pytest

from crosscheck import config, database, sql


@pytest.fixture(scope="session")
def db_path(tmp_path_factory):
    return database.create(tmp_path_factory.mktemp("db") / "nimbus.db")


@pytest.fixture(autouse=True)
def use_test_db(db_path, monkeypatch):
    """Every test reads a freshly built database, never var/nimbus.db."""
    monkeypatch.setattr(config, "DB_PATH", db_path)
    sql.get_schema.cache_clear()
    yield
    sql.get_schema.cache_clear()
