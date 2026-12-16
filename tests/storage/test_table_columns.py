"""`_get_table_columns` puts the table name into SQL text, so it takes only known tables."""
from __future__ import annotations

import sqlite3

import pytest

from src.database import init_db
from src.database.schema import _INSPECTABLE_TABLES, _get_table_columns


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "columns.db"
    init_db(path)
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    yield connection
    connection.close()


@pytest.mark.parametrize("table", sorted(_INSPECTABLE_TABLES))
def test_every_allowed_table_lists_its_columns(conn, table):
    assert _get_table_columns(conn, table)


@pytest.mark.parametrize("table", ["upload_log", "invoices); DROP TABLE invoices; --", ""])
def test_any_other_name_is_refused_before_the_sql_runs(conn, table):
    with pytest.raises(ValueError):
        _get_table_columns(conn, table)
    assert _get_table_columns(conn, "invoices")
