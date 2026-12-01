import asyncio
from typing import Generic, TypeVar

import psycopg
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from insight_mcp.analytics import analyze
from insight_mcp.config import Settings
from insight_mcp.database import Database, ResultShapeError
from insight_mcp.demo import QUERIES, demo_key
from insight_mcp.gemini import Gemini, ModelUnavailable
from insight_mcp.models import Analysis, Catalog, ChartPreference, GeneratedSQL, QueryResult
from insight_mcp.sql_guard import SQLRejected, validate_sql

T = TypeVar("T", bound=BaseModel)


class ToolError(BaseModel):
    code: str
    message: str


class ToolResult(BaseModel, Generic[T]):
    data: T | None = None
    error: ToolError | None = None


def _error(code: str, message: str) -> ToolError:
    return ToolError(code=code, message=message)


def create_mcp(settings: Settings, database: Database, model: Gemini) -> FastMCP:
    server = FastMCP("Insight MCP", stateless_http=True, json_response=True)
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    generator = read_only.model_copy(update={"openWorldHint": not settings.demo_mode})

    @server.tool(annotations=read_only)
    async def discover_schema() -> ToolResult[Catalog]:
        """List queryable PostgreSQL tables, columns, types and foreign keys."""
        try:
            return ToolResult[Catalog](data=await asyncio.to_thread(database.discover))
        except psycopg.Error:
            return ToolResult[Catalog](error=_error("database", "PostgreSQL is unavailable."))

    @server.tool(annotations=generator)
    async def generate_sql(
        question: str = Field(min_length=1, max_length=1500),
        feedback: str = Field(default="", max_length=500),
    ) -> ToolResult[GeneratedSQL]:
        """Generate and validate a SELECT for a natural-language business question."""
        try:
            catalog = await asyncio.to_thread(database.discover)
            tables = {table.name for table in catalog.tables}
            if not tables:
                return ToolResult[GeneratedSQL](
                    error=_error(
                        "database",
                        "No tables are visible to the configured analytics role.",
                    )
                )
            if settings.demo_mode:
                key = demo_key(question)
                if key is None:
                    return ToolResult[GeneratedSQL](
                        error=_error(
                            "unsupported",
                            "Choose a supported demo question or enable Gemini.",
                        )
                    )
                sql = QUERIES[key].format(schema=catalog.schema_name)
            else:
                sql = await model.generate_sql(question, catalog, feedback)
            validated = validate_sql(sql, catalog.schema_name, tables)
            return ToolResult[GeneratedSQL](data=GeneratedSQL(sql=validated))
        except SQLRejected as exc:
            return ToolResult[GeneratedSQL](error=_error("invalid_sql", str(exc)))
        except ModelUnavailable:
            return ToolResult[GeneratedSQL](error=_error("model", "Gemini is unavailable."))
        except psycopg.Error:
            return ToolResult[GeneratedSQL](error=_error("database", "PostgreSQL is unavailable."))

    @server.tool(annotations=read_only)
    async def execute_query(
        sql: str = Field(min_length=1, max_length=12000),
    ) -> ToolResult[QueryResult]:
        """Validate and execute a bounded, read-only PostgreSQL SELECT."""
        try:
            return ToolResult[QueryResult](data=await asyncio.to_thread(database.execute, sql))
        except (SQLRejected, ResultShapeError) as exc:
            return ToolResult[QueryResult](error=_error("invalid_sql", str(exc)))
        except psycopg.errors.QueryCanceled:
            return ToolResult[QueryResult](
                error=_error(
                    "invalid_sql",
                    "The query timed out. Use a narrower filter or simpler aggregation.",
                )
            )
        except (psycopg.ProgrammingError, psycopg.DataError):
            return ToolResult[QueryResult](
                error=_error(
                    "invalid_sql",
                    "PostgreSQL rejected the query. Check columns, types and joins.",
                )
            )
        except psycopg.Error:
            return ToolResult[QueryResult](error=_error("database", "PostgreSQL is unavailable."))

    @server.tool(annotations=read_only)
    def analyze_result(
        result: QueryResult,
        preference: ChartPreference = "auto",
    ) -> ToolResult[Analysis]:
        """Compute numeric summaries and recommend axes and a chart for a query result."""
        try:
            return ToolResult[Analysis](data=analyze(result, preference))
        except ValueError as exc:
            return ToolResult[Analysis](error=_error("invalid_result", str(exc)))

    return server
