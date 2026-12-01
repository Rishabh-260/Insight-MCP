import json
import math
from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

import psycopg

from insight_mcp.config import Settings
from insight_mcp.models import Catalog, Cell, Column, ForeignKey, QueryColumn, QueryResult, Table
from insight_mcp.sql_guard import validate_sql

DEMO_CONTEXT = (
    "The demo covers January through June 2025. Revenue means quantity times unit_price "
    "on completed orders only, in USD. Count orders from the orders table or use "
    "COUNT(DISTINCT order_id) after joining line items."
)

CATALOG_COLUMNS = """
    SELECT c.relname, coalesce(obj_description(c.oid, 'pg_class'), ''), a.attname,
           format_type(a.atttypid, a.atttypmod), coalesce(col_description(c.oid, a.attnum), '')
    FROM pg_class c
    JOIN pg_namespace n ON c.relnamespace = n.oid
    JOIN pg_attribute a ON a.attrelid = c.oid
    WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm')
      AND a.attnum > 0 AND NOT a.attisdropped
      AND has_schema_privilege(n.oid, 'USAGE') AND has_table_privilege(c.oid, 'SELECT')
    ORDER BY c.relname, a.attnum
"""

CATALOG_KEYS = """
    SELECT src.relname, dst.relname, array_agg(sa.attname::text ORDER BY k.ordinality),
           array_agg(da.attname::text ORDER BY k.ordinality)
    FROM pg_constraint fk
    JOIN pg_class src ON src.oid = fk.conrelid
    JOIN pg_class dst ON dst.oid = fk.confrelid
    JOIN pg_namespace ns ON ns.oid = src.relnamespace
    CROSS JOIN LATERAL unnest(fk.conkey, fk.confkey) WITH ORDINALITY AS k(s, d, ordinality)
    JOIN pg_attribute sa ON sa.attrelid = src.oid AND sa.attnum = k.s
    JOIN pg_attribute da ON da.attrelid = dst.oid AND da.attnum = k.d
    WHERE fk.contype = 'f' AND ns.nspname = %s AND src.relnamespace = dst.relnamespace
    GROUP BY fk.oid, src.relname, dst.relname
    ORDER BY src.relname, dst.relname, fk.oid
"""

NUMERIC_OIDS = {20, 21, 23, 26, 700, 701, 1700}
TEMPORAL_OIDS = {1082, 1083, 1114, 1184, 1266}


class ResultShapeError(ValueError):
    pass


def _cell(value: object) -> Cell:
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    return json.dumps(value, default=str, ensure_ascii=False, allow_nan=False)


def _column(name: str, oid: int) -> QueryColumn:
    if oid in NUMERIC_OIDS:
        return QueryColumn(name=name, kind="number")
    if oid in TEMPORAL_OIDS:
        return QueryColumn(name=name, kind="temporal")
    return QueryColumn(name=name, kind="boolean" if oid == 16 else "text")


class Database:
    def __init__(self, settings: Settings):
        self.settings = settings

    @contextmanager
    def _connection(self):
        conn = psycopg.connect(
            self.settings.database_url.get_secret_value(),
            connect_timeout=5,
        )
        with conn:
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL search_path = pg_catalog")
            conn.execute("SET LOCAL standard_conforming_strings = on")
            conn.execute("SET LOCAL TimeZone = 'UTC'")
            conn.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (str(self.settings.statement_timeout_ms),),
            )
            yield conn

    def _catalog(self, conn: psycopg.Connection) -> Catalog:
        schema = self.settings.data_schema
        tables: dict[str, Table] = {}
        columns = conn.execute(CATALOG_COLUMNS, (schema,)).fetchall()
        for name, description, column, typ, comment in columns:
            if name not in tables:
                tables[name] = Table(name=name, description=description)
            tables[name].columns.append(Column(name=column, type=typ, description=comment))
        keys = conn.execute(CATALOG_KEYS, (schema,)).fetchall()
        for source, target, local_cols, remote_cols in keys:
            if source in tables and target in tables:
                tables[source].foreign_keys.append(
                    ForeignKey(
                        columns=local_cols,
                        references_table=target,
                        references_columns=remote_cols,
                    )
                )
        return Catalog(
            schema_name=schema,
            tables=list(tables.values()),
            business_context=DEMO_CONTEXT if self.settings.demo_mode else "",
        )

    def discover(self) -> Catalog:
        with self._connection() as conn:
            return self._catalog(conn)

    def execute(self, sql: str) -> QueryResult:
        with self._connection() as conn:
            catalog = self._catalog(conn)
            validated = validate_sql(
                sql,
                catalog.schema_name,
                {table.name for table in catalog.tables},
            )
            with conn.cursor(name="insight_result") as cursor:
                cursor.execute(validated)
                columns = [_column(col.name, col.type_code) for col in cursor.description or ()]
                if len(columns) > 100 or len({col.name for col in columns}) != len(columns):
                    raise ResultShapeError("Return at most 100 columns with unique column names.")
                rows = cursor.fetchmany(self.settings.max_rows + 1)

        result = QueryResult(
            columns=columns,
            rows=[[_cell(value) for value in row] for row in rows[: self.settings.max_rows]],
            truncated=len(rows) > self.settings.max_rows,
        )
        if len(result.model_dump_json().encode("utf-8")) > 1_000_000:
            raise ResultShapeError("The result is too large. Select fewer columns or aggregate.")
        return result
