import asyncio
from types import SimpleNamespace

from insight_mcp.config import Settings
from insight_mcp.evaluate import CASES, check_facts, compare_rows
from insight_mcp.models import AskRequest, QueryPlan, QueryResult
from insight_mcp.workflow import ask


class Session:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        if name == "generate_sql" and not arguments["feedback"]:
            content = {"error": {"code": "invalid_sql", "message": "Use valid columns."}}
        else:
            content = {
                "data": {
                    "generate_sql": {"sql": "SELECT count(*) AS orders FROM analytics.orders"},
                    "execute_query": {
                        "columns": [{"name": "orders", "kind": "number"}],
                        "rows": [[720]],
                    },
                    "analyze_result": {"row_count": 1, "numeric": []},
                }[name]
            }
        return SimpleNamespace(isError=False, structuredContent=content)


class Model:
    async def plan(self, request):
        return QueryPlan(action="query", question=request.question, chart="table")

    async def answer(self, question, sql, result, analysis):
        return f"There were {result.rows[0][0]} orders."


def test_agent_repairs_once_and_follows_the_selected_query_plan():
    settings = Settings(demo_mode=False, gemini_api_key="unused")
    session = Session()
    response = asyncio.run(ask(AskRequest(question="Count orders"), settings, Model(), session))
    assert response.answer == "There were 720 orders."
    assert response.tools_used == [
        "generate_sql",
        "generate_sql",
        "execute_query",
        "analyze_result",
    ]
    assert session.calls[1][1]["feedback"] == "Use valid columns."
    assert session.calls[-1][1]["preference"] == "table"


def test_demo_clarifies_unsupported_questions_without_querying_data():
    response = asyncio.run(
        ask(AskRequest(question="Count orders"), Settings(demo_mode=True), Model(), Session())
    )
    assert response.status == "clarification"
    assert response.tools_used == []


def test_evaluator_checks_numeric_precision_and_required_facts():
    result = QueryResult(columns=[{"name": "revenue", "kind": "number"}], rows=[["129487.00"]])
    case = CASES[-1]
    assert compare_rows(case, result)
    assert not compare_rows(case, result.model_copy(update={"truncated": True}))
    assert check_facts(case, "Revenue was $129,487.00.")
    assert not check_facts(case, "Revenue was $129,487.50.")
