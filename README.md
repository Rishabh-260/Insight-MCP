# Insight MCP

Insight MCP turns business questions into read-only PostgreSQL queries. The Streamlit workspace shows the answer, an interactive Plotly chart when the result has suitable axes, the returned rows, and the SQL that produced them.

## Run the demo

Use Python 3.11 or newer and Docker with Compose. Run these commands from the project directory.

```sh
docker compose up -d --wait db
python -m venv .venv
```

Activate the environment in both terminals. On Windows PowerShell, use `.\.venv\Scripts\Activate.ps1`. On macOS or Linux, use `source .venv/bin/activate`.

```sh
python -m pip install -e ".[dev]"
python -m uvicorn insight_mcp.api:app --host 127.0.0.1 --port 8000
```

In a second terminal, start the UI.

```sh
python -m streamlit run streamlit_app.py
```

Open [the analytics workspace](http://127.0.0.1:8501) or [the FastAPI reference](http://127.0.0.1:8000/docs). The default configuration runs the supported demo questions against seeded PostgreSQL data from January through June 2025. Try “How did monthly revenue change?”, “Rank regions by completed-order revenue”, or “What tables are available?”. After the monthly question, “What about by region?” uses the previous turn as context. The demo uses fixed SQL templates and generates answers from their actual results.

The Compose service seeds a fresh database volume on first startup. An existing PostgreSQL 17 instance can also be used. Create a database named `insight`, apply [the seed script](sql/demo.sql) as a provisioning role, and set `DATABASE_URL` to the reader connection string.

## Enable Gemini

Copy [.env.example](.env.example) to `.env`, set `DEMO_MODE=false`, and add a Gemini Developer API key as `GEMINI_API_KEY`. Restart FastAPI. `GEMINI_MODEL` selects the model and defaults to `gemini-3.1-flash-lite`. Gemini uses the question and recent turns to choose between data analysis, schema discovery, and a clarification. For data questions it generates SQL from the discovered schema and writes an answer based on returned data. The PostgreSQL credential stays on the API server.

To connect your own data, point `DATABASE_URL` at a dedicated non-owner reader role and set `DATA_SCHEMA` to the curated analytics schema it can read. Add PostgreSQL comments to document table definitions, metric rules, and units. Gemini mode sends questions, recent conversation turns, schema metadata, and bounded query result samples and statistics to the configured Gemini API. The local services bind to loopback by default. Use an authenticated gateway and a dataset appropriate for external processing before sharing access.

## Architecture

```text
Streamlit → FastAPI POST /ask → LangGraph → MCP Streamable HTTP /mcp → PostgreSQL
                                     └──→ Gemini for routing and grounded answers
```

The FastAPI application mounts the MCP Python SDK server at `http://127.0.0.1:8000/mcp`. It connects to that endpoint with the official MCP client. You can point another Streamable HTTP MCP client at the same endpoint to use these tools independently.

| MCP tool | What it does |
| --- | --- |
| `discover_schema` | Lists accessible tables, columns, types, comments, and foreign keys. |
| `generate_sql` | Produces one validated PostgreSQL `SELECT` using the question and schema. |
| `execute_query` | Validates SQL again and executes it in a read-only transaction. |
| `analyze_result` | Computes numeric summaries and chooses chart axes from the returned data. |

The API accepts `POST /ask` with `{"question":"What was total revenue?"}` and up to four prior turns in `history`. Its response includes the answer, query data, visualization specification when applicable, generated SQL and the tools invoked. `GET /health` reports database readiness and the configured mode. If validation or execution rejects generated SQL, the live workflow can attempt one repair using sanitized feedback.

The SQL guard uses PostgreSQL's parser and requires a single `SELECT` from relations discovered in the configured schema. It checks CTEs, locks, functions, casts and explicit operators. The database role has `SELECT` grants and the executor sets a read-only transaction, a controlled search path, a statement timeout, and a bounded server-side cursor. The UI marks truncated results. `MAX_ROWS` and `STATEMENT_TIMEOUT_MS` control these limits.

## Evaluation

With the seeded database and API running, run the benchmark against the configured mode.

```sh
python -m insight_mcp.evaluate
```

The five retail cases report **SQL execution accuracy** against reference rows and **response fact accuracy** against required facts in the answer. The report includes per-question outcomes and exits with a nonzero status when a case fails. Demo mode verifies the application pipeline. Running the same benchmark with Gemini enabled measures model-generated SQL and answers against the same fixtures. Response scoring checks required facts and does not grade overall writing quality or prove the absence of all unsupported claims.

Run `python -m pytest` for the SQL guard, workflow, and evaluator tests. Set `INSIGHT_INTEGRATION=1` with the seeded PostgreSQL instance running to include database integration tests.
