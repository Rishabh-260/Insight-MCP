import re

from insight_mcp.analytics import number
from insight_mcp.models import AskRequest, QueryPlan, QueryResult

PROMPTS = {
    "monthly": "How did monthly revenue change?",
    "regions": "Rank regions by completed-order revenue.",
    "products": "What were the top 5 products by revenue?",
    "statuses": "How many orders were placed by status?",
    "total": "What was total revenue?",
}

QUERIES = {
    "monthly": """
        SELECT date_trunc('month', o.order_date)::date AS month,
               sum(i.quantity * i.unit_price) AS revenue
        FROM {schema}.orders o JOIN {schema}.order_items i USING (order_id)
        WHERE o.status = 'completed' GROUP BY 1 ORDER BY 1
    """,
    "regions": """
        SELECT c.region, sum(i.quantity * i.unit_price) AS revenue
        FROM {schema}.orders o JOIN {schema}.order_items i USING (order_id)
        JOIN {schema}.customers c USING (customer_id)
        WHERE o.status = 'completed' GROUP BY c.region ORDER BY revenue DESC, c.region
    """,
    "products": """
        SELECT p.product_name, sum(i.quantity * i.unit_price) AS revenue
        FROM {schema}.orders o JOIN {schema}.order_items i USING (order_id)
        JOIN {schema}.products p USING (product_id)
        WHERE o.status = 'completed' GROUP BY p.product_name
        ORDER BY revenue DESC, p.product_name LIMIT 5
    """,
    "statuses": """
        SELECT status, count(*) AS orders FROM {schema}.orders
        GROUP BY status ORDER BY orders DESC, status
    """,
    "total": """
        SELECT sum(i.quantity * i.unit_price) AS revenue
        FROM {schema}.orders o JOIN {schema}.order_items i USING (order_id)
        WHERE o.status = 'completed'
    """,
}


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def demo_key(question: str) -> str | None:
    normalized = _normalize(question)
    aliases = {
        "monthly revenue": "monthly",
        "revenue by month": "monthly",
        "revenue by region": "regions",
        "which region generated the most revenue": "regions",
        "top 5 products by revenue": "products",
        "orders by status": "statuses",
        "total revenue": "total",
    }
    by_prompt = {_normalize(prompt): key for key, prompt in PROMPTS.items()}
    return by_prompt.get(normalized) or aliases.get(normalized)


def plan_demo(request: AskRequest) -> QueryPlan:
    question = request.question.strip() or "(blank question)"
    normalized = _normalize(question)
    if normalized in {"what tables are available", "show schema", "what data is available"}:
        return QueryPlan(action="schema", question=question)
    if demo_key(question):
        return QueryPlan(action="query", question=question)
    if normalized == "what about by region" and request.history:
        previous = demo_key(request.history[-1].question)
        if previous in {"monthly", "total"}:
            return QueryPlan(action="query", question=PROMPTS["regions"])
    return QueryPlan(
        action="clarify",
        question=question,
        message="Try a sample question about monthly revenue, regions, top products, or orders "
        "by status. Enable Gemini for open-ended questions.",
    )


def demo_answer(question: str, result: QueryResult) -> str:
    key = demo_key(question)
    rows = result.rows
    if not rows or (key == "total" and rows[0][0] is None):
        return "No matching results were found."
    if key == "statuses":
        counts = ", ".join(f"{count:,} {status}" for status, count in rows)
        return f"The returned order counts are {counts}."
    if key == "total":
        return f"Completed orders generated ${number(rows[0][0]):,.2f} in revenue."
    if key == "monthly":
        first, last = rows[0], rows[-1]
        peak = max(rows, key=lambda row: number(row[1]))
        return (
            f"Monthly revenue went from ${number(first[1]):,.2f} in {str(first[0])[:7]} "
            f"to ${number(last[1]):,.2f} in {str(last[0])[:7]}. "
            f"The highest returned month was {str(peak[0])[:7]} at ${number(peak[1]):,.2f}."
        )
    label, revenue = rows[0]
    return (
        f"{label} led the returned results with ${number(revenue):,.2f} in completed-order revenue."
    )
