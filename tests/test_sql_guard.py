import pytest

from insight_mcp.sql_guard import SQLRejected, validate_sql


def test_accepts_analytical_queries_with_ctes_and_windows():
    validated = validate_sql(
        """
        WITH daily AS (
            SELECT order_date, count(*) AS orders FROM analytics.orders GROUP BY 1
        )
        SELECT order_date, orders, sum(orders) OVER (ORDER BY order_date) AS running_total
        FROM daily ORDER BY order_date
        """,
        "analytics",
        {"orders"},
    )
    assert "analytics.orders" in validated and "running_total" in validated


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE analytics.orders SET status = 'completed'",
        "SELECT * FROM analytics.orders; SELECT * FROM analytics.orders",
        "SELECT * INTO archived FROM analytics.orders",
        "SELECT * FROM analytics.orders FOR UPDATE",
        "WITH removed AS (DELETE FROM analytics.orders RETURNING *) SELECT * FROM removed",
        "SELECT * FROM analytics.private_notes",
        "SELECT * FROM other.orders",
        "SELECT * FROM orders",
        "SELECT * FROM pg_catalog.pg_class",
        "SELECT * FROM analytics.orders CROSS JOIN generate_series(1, 2)",
        "SELECT set_config('application_name', 'test', true) FROM analytics.orders",
        "SELECT 1",
    ],
)
def test_rejects_queries_outside_read_only_analytics_policy(sql):
    with pytest.raises(SQLRejected):
        validate_sql(sql, "analytics", {"orders"})
