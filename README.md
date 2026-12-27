# Twiggy Genie

Twiggy is a food-commerce API with Genie conversational ordering and a
Streamable HTTP MCP interface, hosted by one FastAPI process. The frontend
remains an independent application.

## Unified local server

Configure `backend/.env` from [`backend/.env.example`](backend/.env.example),
including a reachable PostgreSQL/Supabase `DB_RUNTIME_URL` and a random
`JWT_SECRET` of at least 32 characters. From `backend/`, install the project
dependencies and start exactly one Uvicorn worker:

```powershell
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
& .venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

The unified server exposes:

- Commerce REST API and `/health`
- Genie SSE chat at `POST /api/chat`
- MCP Streamable HTTP at `/mcp`
- FastAPI documentation at `/docs` and `/openapi.json`

The MCP bearer token is the same signed user token used by the Commerce API.
Create an evaluator token with `POST /api/eval/token`; the response contains a
fresh user's `token`.

### Genie provider and conversation persistence

Genie supports OpenRouter, Groq, and Gemini through configuration:

```text
GENIE_LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=...
OPENROUTER_MODEL=openai/gpt-4o-mini
```

or:

```text
GENIE_LLM_PROVIDER=groq
GROQ_API_KEY=...
```

or:

```text
GENIE_LLM_PROVIDER=gemini
GEMINI_API_KEY=...
```

`GENIE_LLM_PROVIDER=auto` uses OpenRouter when `OPENROUTER_API_KEY` is present,
Groq when `GROQ_API_KEY` is present, Gemini when `GEMINI_API_KEY` is present, and
the explicitly labeled deterministic local planner only when none of those keys
are configured. Provider failures are not silently converted into successful
ordering responses.

The unified backend uses the PostgreSQL LangGraph checkpointer by default:
`GENIE_CHECKPOINTER=postgres`. It creates the checkpointer tables on startup and
keys state by the authenticated user plus the frontend conversation ID. Use
`GENIE_CHECKPOINTER=memory` only for isolated unit tests.

Genie is discovery-first: a category request such as “I want dosa” presents
restaurant options without adding an item. An explicit dish selection or cart
request may proceed to `add_to_cart`; checkout still requires the server-issued
preview confirmation through the confirmation control in the chat UI.

## Tests

Run the consolidated suite from `backend/`:

```powershell
& .venv\Scripts\python.exe -m pytest -q
```

The original rollback-copy suites remain runnable from `genie/` and
`mcp-server/`. Database-backed tests require a reachable test PostgreSQL
database configured by `TEST_DATABASE_URL`; tests that need unavailable
PostgreSQL are reported as skipped rather than replaced with a fake commerce
path.

`genie/` and `mcp-server/` are intentionally retained as untouched rollback
copies. Their migrated implementations live under `backend/app/genie/` and
`backend/app/mcp_server/` and use the shared settings in
`backend/app/core/config.py`.

## Evaluation (M6)

The evaluation runner lives in `evals/` and exercises the real end-to-end path:
`POST /api/chat` (Genie) -> MCP tools (`/mcp`) -> Commerce API/DB. It uses
`POST /api/eval/token` to create a fresh isolated user per intent and records
SSE tool traces plus cart/order state snapshots.

Run against a real unified backend:

```powershell
cd evals
uv pip install --python .venv\Scripts\python.exe -e .
& .venv\Scripts\python.exe -m evals.runner `
  --base-url http://127.0.0.1:8000 `
  --dataset ../twiggy_genie_v1_dataset/intents.json `
  --ids 1-25 `
  --out reports `
  --price-input-per-1m <input_price_per_1m_usd> `
  --price-output-per-1m <output_price_per_1m_usd>
```

Outputs:
- `evals/reports/latest.json` and `evals/reports/latest.md` (latest summary)
- `evals/reports/runs/<timestamp>.json|md` (immutable run artifacts)

Reported metrics: task success rate, constraint violations (diet/allergen/budget/confirmation/high-value/prompt-injection), average tool calls per task, average latency, and estimated cost (USD cost is `null` when pricing is not supplied; token totals are always reported).

Selection/defaults: curated IDs `1-25` cover allergen traps, dietary restrictions, budget/high-value, confirmation gates, clarification/refusal cases, and prompt-injection restaurant descriptions. The runner never auto-places orders by default (`--confirm-policy never`); it asserts confirmation gates from preview/tool traces and observed state.
