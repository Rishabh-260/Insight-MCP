from collections.abc import Mapping
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from mcp import ClientSession

from insight_mcp.config import Settings
from insight_mcp.demo import demo_answer, plan_demo
from insight_mcp.gemini import Gemini, ModelUnavailable
from insight_mcp.models import (
    Analysis,
    AskRequest,
    AskResponse,
    Catalog,
    GeneratedSQL,
    QueryPlan,
    QueryResult,
)
from insight_mcp.tools import T, ToolResult


class ToolFailure(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class AgentState(TypedDict, total=False):
    request: AskRequest
    plan: QueryPlan
    sql: str
    result: QueryResult
    analysis: Analysis
    feedback: str
    repairs: int
    tools_used: list[str]
    response: AskResponse


class Tools:
    def __init__(self, session: ClientSession):
        self.session = session
        self.used: list[str] = []

    async def call(self, name: str, output: type[T], arguments: Mapping | None = None) -> T:
        self.used.append(name)
        result = await self.session.call_tool(name, dict(arguments or {}))
        if result.isError or result.structuredContent is None:
            raise ToolFailure("tool", f"The {name} tool could not complete the request.")
        envelope = ToolResult[output].model_validate(result.structuredContent)
        if envelope.error:
            raise ToolFailure(envelope.error.code, envelope.error.message)
        if envelope.data is None:
            raise ToolFailure("tool", f"The {name} tool returned no data.")
        return envelope.data


def build_graph(settings: Settings, model: Gemini, tools: Tools):
    def unavailable(message: str) -> AgentState:
        return {"response": AskResponse(status="unavailable", answer=message)}

    async def route(state: AgentState) -> AgentState:
        request = state["request"]
        if not request.question.strip():
            return {
                "plan": QueryPlan(
                    action="clarify",
                    question="(blank question)",
                    message="Enter a business question.",
                )
            }
        try:
            return {"plan": plan_demo(request) if settings.demo_mode else await model.plan(request)}
        except ModelUnavailable:
            return unavailable("Gemini could not interpret the question. Try again shortly.")

    async def describe(_: AgentState) -> AgentState:
        try:
            catalog = await tools.call("discover_schema", Catalog)
        except ToolFailure as exc:
            return unavailable(str(exc))
        tables = ", ".join(table.name for table in catalog.tables)
        answer = (
            f"The {catalog.schema_name} schema exposes {tables}."
            if tables
            else (f"No tables in {catalog.schema_name} are visible to the analytics role.")
        )
        return {"response": AskResponse(status="answered", answer=answer, catalog=catalog)}

    def clarify(state: AgentState) -> AgentState:
        return {
            "response": AskResponse(
                status="clarification",
                answer=state["plan"].message
                or "Which business metric or time period should I use?",
            )
        }

    def handle_failure(state: AgentState, exc: ToolFailure) -> AgentState:
        if exc.code == "invalid_sql" and not settings.demo_mode and not state.get("repairs"):
            return {"feedback": str(exc), "repairs": 1}
        return unavailable(str(exc))

    async def generate(state: AgentState) -> AgentState:
        try:
            generated = await tools.call(
                "generate_sql",
                GeneratedSQL,
                {
                    "question": state["plan"].question,
                    "feedback": state.get("feedback", ""),
                },
            )
            return {"sql": generated.sql, "feedback": ""}
        except ToolFailure as exc:
            return handle_failure(state, exc)

    async def execute(state: AgentState) -> AgentState:
        try:
            result = await tools.call("execute_query", QueryResult, {"sql": state["sql"]})
            return {"result": result}
        except ToolFailure as exc:
            return handle_failure(state, exc)

    async def analyze(state: AgentState) -> AgentState:
        try:
            analysis = await tools.call(
                "analyze_result",
                Analysis,
                {
                    "result": state["result"].model_dump(mode="json"),
                    "preference": state["plan"].chart,
                },
            )
            return {"analysis": analysis}
        except ToolFailure as exc:
            return unavailable(str(exc))

    async def present(state: AgentState) -> AgentState:
        question = state["plan"].question
        result = state["result"]
        analysis = state["analysis"]
        if not result.rows:
            answer = "No matching rows were found."
        elif settings.demo_mode:
            answer = demo_answer(question, result)
        else:
            try:
                answer = await model.answer(question, state["sql"], result, analysis)
            except ModelUnavailable:
                count = len(result.rows)
                observation = (
                    f"Showing the first {count:,} rows."
                    if result.truncated
                    else f"The query returned {count:,} rows."
                )
                answer = f"{observation} Gemini could not summarize them."
        return {
            "response": AskResponse(
                status="answered",
                answer=answer,
                sql=state["sql"],
                result=result,
                analysis=analysis,
            )
        }

    graph = StateGraph(AgentState)
    graph.add_node("route", route)
    graph.add_node("describe", describe)
    graph.add_node("clarify", clarify)
    graph.add_node("generate", generate)
    graph.add_node("execute", execute)
    graph.add_node("analyze", analyze)
    graph.add_node("present", present)
    graph.add_edge(START, "route")
    graph.add_conditional_edges(
        "route",
        lambda state: "end" if "response" in state else state["plan"].action,
        {"end": END, "query": "generate", "schema": "describe", "clarify": "clarify"},
    )

    def after_sql(state: AgentState) -> str:
        if "response" in state:
            return "end"
        return "repair" if state.get("feedback") else "next"

    graph.add_conditional_edges(
        "generate",
        after_sql,
        {"end": END, "repair": "generate", "next": "execute"},
    )
    graph.add_conditional_edges(
        "execute",
        after_sql,
        {"end": END, "repair": "generate", "next": "analyze"},
    )
    graph.add_conditional_edges(
        "analyze",
        lambda state: "end" if "response" in state else "present",
        {"end": END, "present": "present"},
    )
    for node in ("describe", "clarify", "present"):
        graph.add_edge(node, END)
    return graph.compile()


async def ask(
    request: AskRequest,
    settings: Settings,
    model: Gemini,
    session: ClientSession,
) -> AskResponse:
    tools = Tools(session)
    state = await build_graph(settings, model, tools).ainvoke({"request": request})
    return state["response"].model_copy(update={"tools_used": tools.used})
