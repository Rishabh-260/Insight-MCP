from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import psycopg
from fastapi import FastAPI, Response
from mcp import ClientSession
from mcp.client.streamable_http import StreamableHTTPError, streamable_http_client
from mcp.shared.exceptions import McpError

from insight_mcp.config import Settings, get_settings
from insight_mcp.database import Database
from insight_mcp.gemini import Gemini
from insight_mcp.models import AskRequest, AskResponse
from insight_mcp.tools import create_mcp
from insight_mcp.workflow import ask


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    database = Database(settings)
    gemini = Gemini(settings)
    mcp = create_mcp(settings, database, gemini)
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Insight MCP", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    def health(response: Response) -> dict:
        mode = "demo" if settings.demo_mode else "gemini"
        try:
            catalog = database.discover()
        except psycopg.Error:
            response.status_code = 503
            return {"database": "unavailable", "mode": mode, "schema": settings.data_schema}
        if not catalog.tables:
            response.status_code = 503
            return {"database": "empty", "mode": mode, "schema": settings.data_schema}
        return {
            "database": "ready",
            "mode": mode,
            "schema": settings.data_schema,
            "tables": len(catalog.tables),
        }

    @app.post("/ask", response_model=AskResponse)
    async def ask_question(request: AskRequest, response: Response) -> AskResponse:
        try:
            async with httpx.AsyncClient(timeout=50.0, trust_env=False) as http_client:
                async with streamable_http_client(settings.mcp_url, http_client=http_client) as (
                    read,
                    write,
                    _,
                ):
                    async with ClientSession(
                        read,
                        write,
                        read_timeout_seconds=timedelta(seconds=50),
                    ) as session:
                        await session.initialize()
                        answer = await ask(request, settings, gemini, session)
        except* (httpx.HTTPError, McpError, StreamableHTTPError, TimeoutError):
            answer = AskResponse(status="unavailable", answer="The MCP server is unavailable.")
        if answer.status == "unavailable":
            response.status_code = 503
        return answer

    app.mount("/", mcp_app)
    return app


app = create_app()
