# Twiggy Genie

Twiggy is a unified FastAPI food-commerce application with Genie conversational
ordering and a Streamable HTTP MCP interface. The React/Vite frontend remains an
independent application.

The unified backend exposes:

- Commerce REST APIs
- Genie SSE chat at `POST /api/chat`
- MCP Streamable HTTP at `/mcp`
- Health at `/health`
- API documentation at `/docs` and `/openapi.json`

## Quick Start

The commands below are for a fresh clone on Windows PowerShell. Run them from the
repository root unless a command explicitly changes directory.

### A. Prerequisites

- **Python:** 3.11 or newer. The backend package explicitly requires Python `>=3.11`.
- **Node.js:** Node.js 20.19+ or 22.12+. The locked Vite/Rolldown dependencies require
  `^20.19.0 || >=22.12.0`.
- **npm:** included with Node.js. The frontend includes `package-lock.json`, so use
  `npm ci` for a reproducible install.
- **Docker Desktop:** required for the supported PostgreSQL/Caddy Compose setup.
- **Docker Compose:** the `docker compose` CLI included with Docker Desktop.
- **`uv`:** used by the repository instructions to create package environments.
  Install it separately if the `uv` command is not available.
- **PostgreSQL:** PostgreSQL 16 is provided by Docker Compose. An external PostgreSQL
  database can also be used if `DB_RUNTIME_URL` points to it.

Verify the tools:

```powershell
py --list
python --version
node --version
npm --version
docker --version
docker compose version
uv --version
```

### B. Environment setup

Clone and enter the repository:

```powershell
git clone https://github.com/Saxena-1704/twiggy.git
cd twiggy
```

Create the unified backend environment file:

```powershell
Copy-Item backend\.env.example backend\.env
```

Edit `backend/.env` and replace placeholders:

- `DB_RUNTIME_URL`: SQLAlchemy PostgreSQL URL for the runtime database.
- `DB_MIGRATION_URL`: optional migration URL; it can point to the same database.
- `TEST_DATABASE_URL`: a separate PostgreSQL database used by integration tests.
- `JWT_SECRET`: a random value of at least 32 characters.
- `CORS_ORIGINS`: for local Vite, keep
  `http://localhost:5173,http://127.0.0.1:5173`.

Example runtime URL shape, with a placeholder password:

```text
DB_RUNTIME_URL=postgresql+psycopg://twiggy_app:CHANGE_ME@127.0.0.1:5432/twiggy_genie
TEST_DATABASE_URL=postgresql+psycopg://twiggy_app:CHANGE_ME@127.0.0.1:5432/twiggy_genie_test
```

Create the frontend local environment file:

```powershell
"VITE_API_BASE_URL=http://127.0.0.1:8000" | Set-Content -Path frontend\.env.local -Encoding ascii
```

For the Docker Compose backend, create a repository-root `.env` containing the
PostgreSQL password and local Caddy site address:

```powershell
@'
POSTGRES_PASSWORD=CHANGE_ME_TO_A_STRONG_PASSWORD
SITE_ADDRESS=localhost
'@ | Set-Content -Path .env -Encoding ascii
```

The Compose file requires `POSTGRES_PASSWORD`. Keep `.env` files out of source
control. The repository does not include a frontend `.env.example`; the
`VITE_API_BASE_URL` setting is a Vite environment variable and is read by
[frontend/src/api.ts](frontend/src/api.ts).

The backend supports three optional LLM providers:

```text
OPENROUTER_API_KEY=<provider key>
GROQ_API_KEY=<provider key>
GEMINI_API_KEY=<provider key>
```

Set `GENIE_LLM_PROVIDER=openrouter`, `groq`, or `gemini` to select one explicitly.
With `GENIE_LLM_PROVIDER=auto` and no provider key, Genie uses the deterministic local
stub. Provider keys are not required for local startup or the pure unit tests.

The `genie/.env.example` and `mcp-server/.env.example` files belong to the retained
rollback/standalone copies. They are not required for the unified backend started
from `backend/app/main.py`.

### C. Database and backend

#### Option 1: Docker PostgreSQL + direct local Uvicorn

Start only the PostgreSQL service:

```powershell
docker compose up -d db
docker compose ps db
```

Use the same password in `POSTGRES_PASSWORD` and `backend/.env`:

```text
DB_RUNTIME_URL=postgresql+psycopg://twiggy_app:CHANGE_ME@127.0.0.1:5432/twiggy_genie
TEST_DATABASE_URL=postgresql+psycopg://twiggy_app:CHANGE_ME@127.0.0.1:5432/twiggy_genie_test
```

Create the dedicated test database after the container is healthy:

```powershell
docker compose exec db createdb -U twiggy_app twiggy_genie_test
```

The main `twiggy_genie` database is created by the PostgreSQL container.

Create the backend virtual environment and install dependencies:

```powershell
cd backend
py -3.11 -m venv .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
```

Run migrations and seed the supplied dataset:

```powershell
& .venv\Scripts\python.exe -m alembic upgrade head
& .venv\Scripts\python.exe -m app.seed
```

Start exactly one Uvicorn worker:

```powershell
& .venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Local backend URLs:

- API root: `http://127.0.0.1:8000`
- Health: `http://127.0.0.1:8000/health`
- MCP endpoint: `http://127.0.0.1:8000/mcp`
- OpenAPI: `http://127.0.0.1:8000/docs`

Create an evaluator token when testing the API:

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://127.0.0.1:8000/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bangalore","budget":500}'
```

#### Option 2: external PostgreSQL

Set `DB_RUNTIME_URL` and optionally `DB_MIGRATION_URL` in `backend/.env` to the external
database. Create the runtime database and dedicated test database as permitted by that
PostgreSQL installation, then run the migration, seed, and Uvicorn commands shown
above. The runtime role must not be `postgres`, `root`, `superuser`, or another
superuser role.

### D. Frontend

Leave the backend running and open a second PowerShell terminal:

```powershell
cd frontend
npm ci
npm run dev
```

The Vite development server normally uses:

- `http://localhost:5173`
- `http://127.0.0.1:5173`

For local development, `frontend/.env.local` should contain:

```text
VITE_API_BASE_URL=http://127.0.0.1:8000
```

Restart Vite after changing `VITE_API_BASE_URL`.

The production frontend is independent of this local setup:

- Production frontend: `https://twiggy-avs.vercel.app`
- Production API: `https://api.arannav.me`

Do not point a local Vite session at the production API unless that is intentional.

### E. Testing

Keep PostgreSQL running for database-backed tests.

#### Backend tests

From `backend/`:

```powershell
& .venv\Scripts\python.exe -m pytest -q
```

Set `TEST_DATABASE_URL` in `backend/.env` or the process environment to run the
PostgreSQL integration tests. Database-backed tests skip if the test database is not
configured or unavailable. Pure unit tests do not require PostgreSQL.

#### Evaluation assertion tests

From `evals/`:

```powershell
cd evals
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
& .venv\Scripts\python.exe -m pytest -q
```

#### End-to-end evaluation runner

The backend must be running and reachable before starting the runner. PostgreSQL must
also be available. No external LLM key is required if the backend is configured for
the deterministic stub, but real provider evaluation requires the corresponding API
key and provider configuration in `backend/.env`.

Run the curated default 25 intents:

```powershell
cd evals
uv pip install --python .venv\Scripts\python.exe -e .
& .venv\Scripts\python.exe -m evals.runner `
  --base-url http://127.0.0.1:8000 `
  --dataset ..\twiggy_genie_v1_dataset\intents.json `
  --out reports
```

Run all 40 supplied intents:

```powershell
cd evals
& .venv\Scripts\python.exe -m evals.runner `
  --base-url http://127.0.0.1:8000 `
  --dataset ..\twiggy_genie_v1_dataset\intents.json `
  --all `
  --out reports
```

Optional cost configuration is based on model input/output pricing:

```powershell
& .venv\Scripts\python.exe -m evals.runner `
  --base-url http://127.0.0.1:8000 `
  --dataset ..\twiggy_genie_v1_dataset\intents.json `
  --all `
  --out reports `
  --price-input-per-1m <input_price_per_1m_usd> `
  --price-output-per-1m <output_price_per_1m_usd>
```

The runner defaults to `--confirm-policy never`, so it observes previews and
confirmation gates but does not place orders. Use `--confirm-policy always` only for
an explicitly confirmable run.

Reports are written to:

- `evals/reports/latest.json`
- `evals/reports/latest.md`
- `evals/reports/runs/<timestamp>_<git-short-sha>.json`
- `evals/reports/runs/<timestamp>_<git-short-sha>.md`

### F. Docker

Create `backend/.env` and the root `.env` as described in Environment setup. Then run:

```powershell
docker compose up --build -d
docker compose ps
```

Compose starts:

- `db`: PostgreSQL 16 with persistent `pgdata` storage
- `app`: the unified FastAPI backend
- `caddy`: reverse proxy and HTTPS terminator

On container startup, [backend/Dockerfile](backend/Dockerfile) runs Alembic migrations,
seeds the dataset, and starts Uvicorn on port 8000. PostgreSQL is also initialized
with `twiggy_genie` by the Compose environment.

With `SITE_ADDRESS=localhost`, the host-side API port mapping is:

- `http://localhost:8080`
- `http://localhost:8080/health`
- `http://localhost:8080/mcp`

Port `443` is also mapped by Compose, but certificate behavior depends on Caddy and
the configured site address.

Docker Compose does **not** start the Vercel-hosted frontend. Start Vite separately
with `npm run dev` and point `VITE_API_BASE_URL` to the desired backend origin.

Useful Compose commands:

```powershell
docker compose logs -f app
docker compose restart app
docker compose down
```

## Troubleshooting

### `DB_RUNTIME_URL` or PostgreSQL connection fails

- Confirm the database container is healthy:
  `docker compose ps db`.
- Confirm the password in `backend/.env` matches the PostgreSQL password used by
  Compose.
- When FastAPI runs outside Docker and PostgreSQL uses Docker port 5432, use
  `127.0.0.1:5432`, not the Compose service name `db`.
- Ensure `DB_RUNTIME_URL` uses a non-superuser role such as `twiggy_app`.

### Integration tests are skipped

Set `TEST_DATABASE_URL` to a dedicated test database and confirm it is reachable.
The test fixture creates and drops tables in that database; it does not require or
replace the runtime database.

### `JWT_SECRET` validation fails

Set `JWT_SECRET` to a generated random string of at least 32 characters. Do not
commit or share the value.

### The frontend cannot reach the backend

- Confirm FastAPI is listening on port 8000 or that Compose Caddy is listening on
  port 8080.
- Confirm `frontend/.env.local` contains the intended `VITE_API_BASE_URL`.
- Restart `npm run dev` after changing Vite environment variables.
- For local Vite, ensure `CORS_ORIGINS` includes `http://localhost:5173` and/or
  `http://127.0.0.1:5173`.

### Genie is using an unexpected provider

`GENIE_LLM_PROVIDER=auto` selects OpenRouter, Groq, or Gemini in that order based on
which key is present. Set the provider explicitly or remove provider keys to use the
deterministic stub.

### Docker Compose reports a missing `POSTGRES_PASSWORD`

Create the repository-root `.env` or export the variable in the shell before running
`docker compose`. The password is required by `docker-compose.yml`.

### Migrations or seeding fail

Run migrations before seeding, and confirm the database URL is reachable:

```powershell
cd backend
& .venv\Scripts\python.exe -m alembic upgrade head
& .venv\Scripts\python.exe -m app.seed
```

The seeder reads JSON files from `twiggy_genie_v1_dataset/` and is designed to be
idempotent.

## Genie provider and conversation persistence

Genie supports OpenRouter, Groq, Gemini, and a deterministic local stub:

```text
GENIE_LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=<provider key>
OPENROUTER_MODEL=openai/gpt-4o-mini
```

Or use Groq/Gemini equivalents from `backend/.env.example`.

The unified backend uses the PostgreSQL LangGraph checkpointer by default:
`GENIE_CHECKPOINTER=postgres`. It creates the checkpointer tables on startup and
keys state by the authenticated user plus the frontend conversation ID. Use
`GENIE_CHECKPOINTER=memory` only for isolated unit tests.

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for system boundaries, database design,
MCP tools, confirmation flow, Genie graph, evaluation architecture, and deployment.
