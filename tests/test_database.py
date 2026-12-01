import os

import psycopg
import pytest

from insight_mcp.config import Settings
from insight_mcp.database import Database

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("INSIGHT_INTEGRATION") != "1", reason="requires seeded PostgreSQL"
    ),
]


def test_database_discovers_schema_and_enforces_row_limit():
    database = Database(Settings(max_rows=2))
    catalog = database.discover()
    assert {table.name for table in catalog.tables} == {
        "customers",
        "orders",
        "order_items",
        "products",
    }
    orders = next(table for table in catalog.tables if table.name == "orders")
    assert orders.foreign_keys[0].references_table == "customers"
    result = database.execute(f"SELECT order_id FROM {catalog.schema_name}.orders ORDER BY 1")
    assert result.columns[0].kind == "number"
    assert result.rows == [[1], [2]] and result.truncated


def test_demo_database_role_has_select_only():
    settings = Settings()
    with psycopg.connect(settings.database_url.get_secret_value()) as conn:
        assert conn.execute("SHOW transaction_read_only").fetchone() == ("on",)
        privileges = conn.execute("""
            SELECT has_table_privilege('analytics.orders', 'SELECT'),
                   has_table_privilege('analytics.orders', 'UPDATE, INSERT, DELETE, TRUNCATE'),
                   has_database_privilege(current_database(), 'TEMPORARY')
        """).fetchone()
        assert privileges == (True, False, False)
