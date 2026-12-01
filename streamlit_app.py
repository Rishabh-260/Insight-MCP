import httpx
import streamlit as st

from insight_mcp.charts import make_chart
from insight_mcp.config import get_api_url
from insight_mcp.demo import PROMPTS
from insight_mcp.models import AskRequest, AskResponse, Turn

API_URL = get_api_url()
STARTERS = (
    ("monthly", ":material/show_chart:"),
    ("regions", ":material/public:"),
    ("products", ":material/bar_chart:"),
    ("statuses", ":material/receipt_long:"),
)

st.set_page_config(page_title="Insight MCP", page_icon=":material/insights:", layout="wide")
st.html("""
    <style>
      [data-testid="stMainBlockContainer"] {max-width: 1040px; padding-top: 4.1rem;}
      [data-testid="stSidebar"] [data-testid="stSidebarContent"] {padding-top: 1.15rem;}
      [data-testid="stSidebar"] h2 {font-size: 1.35rem;}
      [data-testid="stSidebar"] hr {margin: 1.2rem 0; opacity: 0.35;}
      .insight-hero {
        background: radial-gradient(ellipse at 92% 12%, #d7e9be 0%, transparent 62%), #e9efe0;
        border: 1px solid #dce8d5; border-radius: 22px; padding: clamp(1.5rem, 5vw, 3rem);
      }
      .insight-hero h1 {
        font-family: Georgia, serif; font-weight: 500; letter-spacing: -0.055em;
        color: #17362a; font-size: clamp(2.55rem, 5.5vw, 4.35rem); line-height: 0.98;
        padding: 0; margin: 0 0 1rem;
      }
      .insight-hero p {color: #365447; max-width: 29rem; margin: 0; font-size: 1rem;}
      [class*="st-key-starter_"] button {
        min-height: 3.45rem; justify-content: flex-start; text-align: left;
        background: #fffef9; border-color: #dfe8dc; border-radius: 12px;
        padding: .65rem .95rem;
      }
      [class*="st-key-starter_"] button:hover {background: #eaf1e4; border-color: #8aad95;}
      [data-testid="stText"] {white-space: pre-wrap; overflow-wrap: anywhere;}
      [data-testid="stChatMessage"] {border-radius: 14px;}
      @media (max-width: 640px) {
        [data-testid="stMainBlockContainer"] {padding-top: 3.9rem;}
      }
    </style>
""")


@st.cache_data(ttl=8, show_spinner=False)
def workspace_status() -> dict:
    try:
        return httpx.get(f"{API_URL}/health", timeout=3, trust_env=False).json()
    except (httpx.HTTPError, ValueError):
        return {"database": "offline"}


def send_question(request: AskRequest) -> AskResponse:
    try:
        response = httpx.post(
            f"{API_URL}/ask",
            json=request.model_dump(mode="json"),
            timeout=150,
            trust_env=False,
        )
        if response.status_code in (200, 503):
            return AskResponse.model_validate_json(response.content)
        response.raise_for_status()
    except (httpx.HTTPError, ValueError):
        pass
    return AskResponse(
        status="unavailable",
        answer="The analytics API is unreachable. Check that FastAPI is running.",
    )


def show_answer(answer: AskResponse, index: int) -> None:
    if answer.status == "unavailable":
        st.error(answer.answer)
        return
    st.text(answer.answer)
    if answer.catalog:
        for table in answer.catalog.tables:
            with st.expander(table.name):
                if table.description:
                    st.text(table.description)
                st.dataframe(
                    [column.model_dump() for column in table.columns],
                    hide_index=True,
                )
                for fk in table.foreign_keys:
                    st.text(
                        f"{', '.join(fk.columns)} → {fk.references_table}"
                        f"({', '.join(fk.references_columns)})",
                    )
    if answer.result is None:
        return
    result = answer.result
    if result.truncated:
        st.caption(f"Showing the first {len(result.rows):,} rows returned by the query.")
    figure = (
        make_chart(result, answer.analysis.chart)
        if answer.analysis and answer.analysis.chart
        else None
    )
    if figure is not None:
        chart_tab, data_tab, sql_tab = st.tabs(["Chart", "Data", "SQL"])
        with chart_tab:
            st.plotly_chart(
                figure,
                theme=None,
                key=f"plot_{index}",
                config={"displaylogo": False, "responsive": True},
            )
    else:
        data_tab, sql_tab = st.tabs(["Data", "SQL"])
    with data_tab:
        rows = [dict(zip((column.name for column in result.columns), row)) for row in result.rows]
        if rows:
            st.dataframe(rows, hide_index=True)
        else:
            st.caption("The query returned zero rows.")
    with sql_tab:
        st.code(answer.sql or "", language="sql")
        if answer.tools_used:
            st.caption(" → ".join(answer.tools_used))


def queue(question: str) -> None:
    st.session_state.pending_question = question


def clear() -> None:
    st.session_state.messages = []
    st.session_state.pop("pending_question", None)


st.session_state.setdefault("messages", [])
status = workspace_status()
with st.sidebar:
    st.markdown("## :material/insights: Insight MCP")
    st.button("New conversation", icon=":material/add:", on_click=clear, width="stretch")
    st.divider()
    st.markdown("**Data source**")
    if status.get("database") == "ready":
        st.caption(f"Connected · PostgreSQL · {status['tables']} tables")
        st.caption("Synthetic retail dataset" if status.get("mode") == "demo" else "Gemini enabled")
        st.button(
            "Explore available tables",
            icon=":material/database:",
            on_click=queue,
            args=("What tables are available?",),
            width="stretch",
        )
    else:
        st.caption(
            {
                "empty": "No tables available to the reader role",
                "unavailable": "PostgreSQL unavailable",
                "offline": "Analytics API offline",
            }.get(status.get("database"), "Connection status unknown")
        )

if not st.session_state.messages:
    st.html("""
        <section class="insight-hero">
          <h1>Ask your data.</h1>
          <p>Get business answers, explore the results, and inspect the SQL behind each query.</p>
        </section>
    """)
    st.markdown("### Try a question")
    left, right = st.columns(2)
    for i, (key, icon) in enumerate(STARTERS):
        with left if i % 2 == 0 else right:
            st.button(
                PROMPTS[key],
                icon=icon,
                key=f"starter_{key}",
                width="stretch",
                on_click=queue,
                args=(PROMPTS[key],),
            )
else:
    st.title("Analytics conversation")

for index, (question, answer) in enumerate(st.session_state.messages):
    with st.chat_message("user"):
        st.text(question)
    with st.chat_message("assistant", avatar=":material/insights:"):
        show_answer(answer, index)

typed = st.chat_input("Ask about revenue, products, orders, or customers", max_chars=1000)
question = st.session_state.pop("pending_question", None) or typed
if question and question.strip():
    history = [
        Turn(question=q, answer=answer.answer[:1500])
        for q, answer in st.session_state.messages
        if answer.status != "unavailable"
    ][-4:]
    with st.chat_message("user"):
        st.text(question)
    with st.chat_message("assistant", avatar=":material/insights:"):
        with st.spinner("Checking the data…"):
            answer = send_question(AskRequest(question=question.strip(), history=history))
    st.session_state.messages.append((question.strip(), answer))
    st.rerun()
