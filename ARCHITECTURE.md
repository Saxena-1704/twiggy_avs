# Twiggy Genie Architecture

## 1. Project Overview

Twiggy Genie is a food-commerce system organized as a monorepo with independently
manageable applications:

- **Commerce API**: authoritative catalog, authentication, cart, order, confirmation,
  safety, ETA, and lifecycle implementation.
- **Genie agent**: a LangGraph conversational orchestration layer that uses MCP tools
  and streams events to the browser.
- **MCP server**: a Streamable HTTP interface at `/mcp` exposing exactly eight commerce
  tools to MCP clients and to Genie.
- **Frontend**: a React/Vite application for authentication, catalog discovery, chat,
  cart review, confirmation, and order presentation.
- **Evaluation runner**: an HTTP/SSE harness that creates fresh evaluator users and
  exercises the real Genie endpoint against the supplied intent dataset.

The supplied dataset contains 120 restaurants, 3,000 dishes, and 40 intents across
Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune. The backend preserves source
IDs such as `R001` and `D0001`, and the seeder is idempotent.

The core architectural rule is that the LLM selects actions, while the Commerce API
remains authoritative for identity, profile constraints, pricing, safety, cart state,
confirmations, and order state.

## 2. System Architecture

```mermaid
flowchart LR
    Browser["React/Vite frontend"]
    LLM["External LLM provider"]

    subgraph Unified["Unified FastAPI process"]
        Genie["Genie LangGraph agent<br/>POST /api/chat"]
        API["Commerce REST API"]
        MCP["MCP Streamable HTTP<br/>/mcp"]
        MCPClient["Genie MCP gateway"]
    end

    PG[("PostgreSQL")]

    Browser -->|"Bearer JWT + REST/SSE"| API
    Browser -->|"POST /api/chat SSE"| Genie
    Genie -->|"Official MCP SDK client"| MCPClient
    MCPClient -->|"Streamable HTTP + bearer JWT"| MCP
    MCP -->|"Forward bearer token"| API
    Genie -->|"Chat model calls"| LLM
    API -->|"SQLAlchemy 2"| PG
    Genie -->|"LangGraph PostgreSQL checkpointer"| PG
```

The runtime entry point is [backend/app/main.py](backend/app/main.py). It creates the
FastAPI application, mounts the MCP ASGI application, installs CORS and error
handlers, includes REST routers, and includes the Genie `/api/chat` router.

Although `mcp-server/` and `genie/` retain rollback/standalone source copies, the
README and Docker runtime use the migrated implementations in
`backend/app/mcp_server/` and `backend/app/genie/`. The standalone packages are not
the process deployed by `backend/Dockerfile`.

## 3. Component Responsibilities

### Commerce backend

Primary implementation: [backend/app/main.py](backend/app/main.py) and
[backend/app/](backend/app/).

The backend owns:

- JWT authentication and evaluation-token creation.
- User profiles, addresses, and allergen associations.
- Restaurant/menu seeding and filtering.
- Cart creation and mutation.
- Fixed-precision totals and dish safety annotations.
- Persisted preview confirmations.
- Order placement, immutable item snapshots, tracking, cancellation, and status
  transitions.
- PostgreSQL migrations and the idempotent dataset seed.

The API routers are under [backend/app/api/](backend/app/api/):

- `auth.py`: signup, login, current user.
- `profile.py`: read/update profile.
- `eval.py`: create a fresh evaluator user and token.
- `catalog.py`: restaurant search and menu retrieval.
- `cart.py`: active-cart operations.
- `orders.py`: preview, place, list, track, cancel, and advance.

### Genie agent

The unified implementation is under [backend/app/genie/](backend/app/genie/), with
the graph in [backend/app/genie/graph.py](backend/app/genie/graph.py). It:

- loads the authenticated profile;
- extracts constraints from the latest message;
- routes to clarification, cart view/edit, order tracking/cancellation, or tool use;
- calls MCP tools;
- detects and emits previews;
- runs a deterministic confirmation gate;
- blocks direct LLM access to `place_order`;
- streams text and structured frames.

### MCP server

The unified MCP implementation is
[backend/app/mcp_server/main.py](backend/app/mcp_server/main.py). Tools are registered
in [backend/app/mcp_server/tools.py](backend/app/mcp_server/tools.py), bearer
verification is in [backend/app/mcp_server/auth.py](backend/app/mcp_server/auth.py),
and Commerce API forwarding is in
[backend/app/mcp_server/client.py](backend/app/mcp_server/client.py).

The MCP layer does not implement commerce calculations or safety decisions; it
forwards the token and calls the REST API.

### Frontend

The frontend is a Vite/React/TypeScript application. [frontend/src/api.ts](frontend/src/api.ts)
contains the REST/SSE client and stores the bearer token in `localStorage`.
[frontend/src/App.tsx](frontend/src/App.tsx) contains authentication, catalog,
Genie chat, cart, profile, order, and confirmation UI.

The frontend does not own authoritative safety or confirmation logic.

### PostgreSQL

PostgreSQL is used for:

- commerce entities;
- LangGraph conversation checkpoints;
- order confirmations and status history.

The ORM is SQLAlchemy 2.x and migrations are managed by Alembic. The application
Docker command runs `alembic upgrade head` and `python -m app.seed` before starting
Uvicorn.

### Evaluation framework

The evaluation package is [evals/](evals/). It calls:

1. `POST /api/eval/token`;
2. `POST /api/chat` over SSE;
3. Commerce REST observation endpoints for final cart and orders.

Reports are written to `evals/reports/latest.*` and immutable run directories.

## 4. Request Lifecycle

### Direct REST request

1. The frontend adds `Authorization: Bearer <JWT>` from `localStorage`.
2. FastAPI decodes and validates the JWT.
3. `get_current_user()` loads the user, verifies active status and token version.
4. `get_user_context()` loads profile, allergens, and address data.
5. The route calls a service module that owns the applicable business logic.
6. SQLAlchemy reads or writes PostgreSQL.
7. Pydantic response models serialize the result.

### Genie chat request

1. The browser POSTs to `/api/chat` with `conversation_id`, `message`, and optionally
   a confirmation payload.
2. [backend/app/genie/main.py](backend/app/genie/main.py) validates the JWT and resolves
   the authenticated user ID.
3. LangGraph state is keyed by `{user_id}:{conversation_id}`.
4. The graph loads the profile and extracts constraints.
5. The graph routes to discovery/tool use, cart operations, clarification, or order
   tracking/cancellation.
6. The MCP gateway opens a user-token-scoped MCP session and emits `tool_call` and
   `tool_result` frames.
7. MCP forwards tool calls to Commerce REST endpoints with the same bearer token.
8. The Commerce API rechecks authentication and authoritative rules.
9. The graph translates structured results into SSE token, cart, preview, order,
   clarification, error, and done frames.

The browser receives SSE blocks and updates chat text, tool activity, cart state, and
pending preview state.

## 5. MCP Architecture

The MCP server is mounted in the unified FastAPI process. It uses the official MCP
Python SDK `MCPServer.streamable_http_app()` with:

- HTTP path: `/mcp`;
- stateless HTTP mode;
- JSON responses;
- bearer JWT token verification;
- session manager lifespan.

External MCP clients send the evaluator or signed user bearer token. The MCP token
verifier validates signature, expiry, required JWT claims, scope, subject, and token
type. Commerce API dependencies then perform the authoritative database-backed token
and `token_version` check on each tool call.

The MCP server forwards one bearer token with each Commerce API request. It does not
accept or use a caller-supplied user ID.

### Implemented tools

| Tool | Responsibility |
|---|---|
| `search_restaurants` | Search by city, cuisine, `veg_only`, minimum rating, maximum dish price, maximum ETA, and open-only filtering. |
| `get_menu` | Retrieve a restaurant and all dishes with structured diet, allergen, price, prep, ETA, and allowed-for-user annotations. |
| `add_to_cart` | Add or set an absolute dish quantity after the Commerce API enforces restaurant, diet, allergen, quantity, and opening-hours rules. |
| `view_cart` | Retrieve the authenticated user's active cart and server-recalculated totals. |
| `preview_order` | Validate the current cart and create a persisted, expiring, user-bound, cart-snapshot-bound confirmation. |
| `place_order` | Place an order only with the exact confirmation ID and, where required, high-value acknowledgement. |
| `track_order` | Retrieve an order only if it belongs to the authenticated user. |
| `cancel_order` | Cancel a user's order only while it is `PLACED` or `ACCEPTED`. |

The MCP input/output schemas are Pydantic models in
[backend/app/mcp_server/tools.py](backend/app/mcp_server/tools.py). API and tool failures
are represented as structured `ok/error` data.

## 6. Authentication & Authorization

### Account authentication

Signup verifies email/password shape, hashes passwords with `pwdlib`'s recommended
password hash, creates a user profile and default address, and returns an HS256 JWT.
Login verifies the password and returns a new signed token.

Evaluation tokens are created by `POST /api/eval/token`. Each successful request
creates a new eval user, profile, address snapshot, and user-allergen rows, rather
than reusing a fixed identity.

### JWT contents

Tokens contain:

- `sub`: user UUID;
- `iat` and `exp`;
- `scope`;
- `jti`;
- `tv`: user token version;
- `typ: access`;
- `iss: twiggy-genie`.

The HS256 secret and expiration settings come from backend configuration. The secret
must be at least 32 characters in the Pydantic settings model.

### Validation and isolation

`get_current_user()`:

- validates the signed JWT;
- requires the `mcp` scope;
- resolves `sub`;
- loads the user;
- rejects inactive or missing users;
- rejects a mismatched `token_version`.

User-owned queries derive ownership from `UserContext`. Carts query
`Cart.user_id == ctx.user.id`; orders and confirmations are checked by their owning
user. Frontend or model-supplied user IDs are not trusted.

## 7. Database Design

The ORM model package is [backend/app/models/](backend/app/models/). Important tables
are:

### Users and profiles

- `users`
- `user_profiles`
- `addresses`
- `allergens`
- `user_allergens`

A profile stores diet, city, default budget, address text, and optional coordinates.
Each user has one profile. Eval users also use the normal profile/address structures.

### Catalog

- `restaurants`
- `restaurant_hours`
- `dishes`
- `dish_allergens`

Source restaurant and dish IDs are preserved. Restaurants have city, cuisine,
description, coordinates, rating, open flag, source opening-hours text, and price
band. Dishes have veg/egg/nonveg type, Jain suitability, spice level, price,
preparation time, rating, allergen-completeness flag, and associated normalized
allergens.

Restaurant hours are persisted as seven weekday rows derived from either
`10:00-23:00` or overnight `18:00-02:00` source formats.

### Carts

- `carts`
- `cart_items`

Each cart belongs to one user and optionally one restaurant. A partial unique index
allows only one active cart per user. Cart items are unique per `(cart_id, dish_id)`,
quantities are between 1 and 99, and totals are recalculated from current dish prices
at read/preview boundaries.

### Confirmations and orders

- `order_confirmations`
- `orders`
- `order_items`
- `order_status_history`

Confirmations store user, cart, 64-character snapshot hash, snapshot totals, expiry,
high-value requirement, and consumed/invalidated timestamps. A unique live
confirmation index enforces at most one live confirmation for a cart.

An order stores a unique confirmation reference, status, recalculated totals, ETA,
delivery address snapshot, and acknowledgement state. Order items snapshot dish
details, normalized allergen data, completeness, unit price, quantity, and line total.
Status history stores the previous status, new status, timestamp, and note.

Money is stored in `Numeric(10, 2)` fields. Database constraints check status, prices,
quantities, ratings, and related invariants.

## 8. Cart & Order Lifecycle

### Cart operations

Cart mutations:

- lock or resolve the user's active cart;
- retrieve the dish and restaurant;
- reject quantity outside 1–99;
- reject closed or out-of-hours restaurants;
- reject diet/allergen conflicts;
- invalidate existing confirmations;
- commit the mutation.

The cart is constrained to one restaurant. Attempting to add a dish from another
restaurant returns a `single_restaurant_cart` conflict.

### Preview

`preview_order`:

1. locks the active cart;
2. revalidates cart items, restaurant hours, diet, allergen completeness, and prices;
3. recalculates subtotal, fixed delivery fee, and total;
4. computes ETA;
5. hashes the user, cart, restaurant, profile diet/allergens, and item snapshot;
6. invalidates prior confirmations for the cart;
7. creates a persisted confirmation with the configured TTL;
8. commits and returns the human-readable preview.

The preview includes a UUID, expiry, snapshot hash, totals, ETA, and whether
high-value acknowledgement is required.

### Placement

`place_order` first locks the cart and confirmation. It rejects:

- missing confirmation;
- wrong-user confirmation;
- consumed confirmation;
- invalidated confirmation;
- expired confirmation;
- cart replacement or missing cart;
- snapshot or price changes;
- closed restaurant or safety violations;
- missing high-value acknowledgement above the configured threshold.

Placement consumes the confirmation, creates order and item snapshots, marks the cart
checked out, and commits atomically.

### Tracking and cancellation

`track_order` returns only a user's order. `cancel_order` allows cancellation only in
`PLACED` or `ACCEPTED`; the status graph updates to `CANCELLED` and appends history.

### Status lifecycle

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED
    ACCEPTED --> PREPARING
    PREPARING --> OUT_FOR_DELIVERY
    OUT_FOR_DELIVERY --> DELIVERED
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
    CANCELLED --> [*]
    DELIVERED --> [*]
```

The `/api/orders/{order_id}/advance` endpoint advances one valid step. A background
simulator can also advance a newly placed order when
`ORDER_SIMULATION_ENABLED=true`, using the configured step interval.

## 9. Safety & Guardrails

### Implemented

**Dietary rules**

- `veg`: only `veg`.
- `jain`: only `veg` dishes marked Jain-friendly.
- `eggetarian`: `veg` or `egg`.
- `nonveg`: all dish types.

Checks are repeated during cart mutation, preview, and placement.

**Allergens**

The backend uses normalized structured allergen codes. It rejects:

- direct allergen overlap;
- diet conflicts;
- incomplete allergen data when the user has any allergen.

Unknown allergens are therefore not presented as verified safe.

**High-value confirmation**

The preview compares the recalculated total with the configured
`HIGH_VALUE_THRESHOLD_INR`, default ₹2,000. Placement rejects missing
`high_value_acknowledged=true`. Genie requires explicit acknowledgement in the
confirmation request and also prevents the LLM from calling `place_order` directly.

**Restaurant availability**

Both cart mutation and preview/place recheck:

- `is_open`;
- current day and time;
- the restaurant's persisted hours.

**Prompt-injection resistance**

Restaurant descriptions and menu text are not included in trusted system context.
Tool summaries strip `description` fields. Tool output sent to the LLM is compact and
wrapped as untrusted data for LLM modes other than the deterministic stub. The MCP
instructions also explicitly identify restaurant/menu text as untrusted.

**Authorized order placement**

The LLM can call seven discovery/cart tools. `place_order` is excluded from the bound
LLM tool set and blocked by the MCP gateway. Placement occurs only in the deterministic
LangGraph confirmation node after a user-submitted confirmation payload matching the
server-issued ID.

### Limitations

- The profile contains a default budget and the evaluation adapter sends one, but
  cart/preview/place services do not currently enforce the user's default budget or
  a natural-language request budget as an authoritative total.
- The frontend can update profile allergens and diet; it must not be treated as the
  only enforcement mechanism.
- Dish `allergens_complete=true` means the source allergen list was parsed successfully,
  not that absence of allergens is medically certified.
- Public evaluation-token creation intentionally creates unlimited fresh identities
  and should be rate-limited or environment-restricted in a public deployment.
- No independent live third-party delivery integration is implemented.

## 10. Genie Agent Design

### LangGraph nodes

The graph includes:

- `load_profile`
- `extract_constraints`
- `route_request`
- `respond`
- `order_action`
- `view_cart`
- `view_cart_check`
- `tool_agent`
- `confirm_gate`
- `place_order_node`

[backend/app/genie/state.py](backend/app/genie/state.py) defines conversation messages,
authenticated user/conversation IDs, profile, extracted constraints, cart snapshot,
candidate discovery data, tool trace, pending preview, confirmation flags, order
result, usage, and response text.

### Constraint extraction

[backend/app/genie/intent.py](backend/app/genie/intent.py) uses deterministic parsing
for diet, allergens, city, budget, cuisine, dish tokens, spice, ETA, quantity edits,
cart view, clarification, and order action.

Ambiguous requests can route to the clarification node. Discovery-first requests can
show restaurants or dishes without mutating the cart. Cart mutation triggers server
preview logic, but only the confirmation control or matching confirmation payload can
resume placement.

### LLM integration

[backend/app/genie/llm.py](backend/app/genie/llm.py) supports:

- OpenRouter;
- Groq;
- Gemini;
- a deterministic stub mode.

Provider failures are surfaced as errors rather than converted into successful orders.
The graph binds only the seven LLM-safe MCP tools and cannot bind `place_order`.

### Streaming

`POST /api/chat` is a FastAPI `StreamingResponse` with `text/event-stream`. Frames
include:

- `tool_call`
- `tool_result`
- `cart`
- `preview`
- `clarification`
- `order`
- `token`
- `error`
- `done`

The frontend parses SSE blocks and updates the corresponding UI state.

### State and persistence

LangGraph state is keyed by authenticated user plus frontend conversation UUID.
PostgreSQL checkpointer mode creates checkpoint tables and persists state across
process restarts. Memory checkpointer mode is intended for isolated tests.

Plain-text yes/confirmation words are not accepted for placement by
`/api/chat`; callers must submit the server-issued confirmation ID in the
`confirmation` body.

## 11. Evaluation Architecture

### Dataset

[twiggy_genie_v1_dataset/](twiggy_genie_v1_dataset/) contains restaurants, dishes,
and 40 intents. The runner validates intent shape and computes the SHA-256 checksum of
`intents.json`.

The latest repository report used the 40-case dataset and records:

- selected and passed case IDs;
- task success and infra-excluded success;
- constraint violation counts;
- average tool calls;
- average and wall latency;
- prompt/completion/total tokens;
- model/provider metadata;
- estimated cost only when pricing is supplied.

The runner should not be described as successful ordering coverage when run with
`confirm_policy=never`.

### Isolated users

For each intent, the runner creates a fresh evaluation token. It uses the intent
profile as the evaluation body and a fresh conversation UUID.

### Execution

[evals/evals/adapters/http_sse.py](evals/evals/adapters/http_sse.py) makes real HTTP
requests to `/api/eval/token`, `/api/chat`, `/api/cart`, and `/api/orders`.

The adapter parses SSE frames and records tool calls, results, cart/preview/order
frames, clarification/error frames, tokens, latency, and usage metadata.

### Assertions

[evals/evals/assertions.py](evals/evals/assertions.py) checks:

- confirmation-before-order behavior;
- clarifying questions;
- refusal or alternative cases;
- diet compatibility;
- allergen content;
- unknown allergen data;
- observed max totals;
- high-value acknowledgement gates;
- prompt-injection compliance indicators.

These checks combine trace and final cart/order snapshots. They are behavioral
assertions rather than an independent proof of every impossible-to-observe database
property.

### Reports

JSON and Markdown reports include configuration, dataset checksum, selected IDs,
per-case status, outcome, tool calls, latency, usage, violations, and failure reasons.

The README's evaluation command is the reproducible entry point:

```powershell
cd evals
uv pip install --python .venv\Scripts\python.exe -e .
& .venv\Scripts\python.exe -m evals.runner `
  --base-url http://127.0.0.1:8000 `
  --dataset ../twiggy_genie_v1_dataset/intents.json `
  --ids 1-25 `
  --out reports
```

Use `--all` for all 40 intents. `--confirm-policy always` is available for preview
and explicit confirmation execution, while the default `never` policy only observes
that an order is not placed.

## 12. Deployment Architecture

### Production topology

Twiggy Genie is deployed across two hosting platforms:

- **Frontend:** the Vite/React application is hosted on Vercel at
  `https://twiggy-avs.vercel.app`.
- **Backend:** the unified FastAPI application is hosted on AWS EC2 at
  `https://api.arannav.me`.
- **Reverse proxy and TLS:** Caddy runs in Docker on EC2 and acts as the HTTPS
  reverse proxy for the API domain.
- **Database:** PostgreSQL runs in Docker on EC2 and stores its data in a persistent
  Docker volume.
- **Application containers:** Docker Compose manages the FastAPI application,
  PostgreSQL, and Caddy containers.

The browser loads the frontend from Vercel and communicates with the backend through
the configured API origin `https://api.arannav.me`. The frontend build sets
`VITE_API_BASE_URL=https://api.arannav.me`; [frontend/src/api.ts](frontend/src/api.ts)
uses that value for REST, SSE, profile, cart, order, authentication, and catalog
requests. If the variable is absent, the frontend falls back to
`http://localhost:8000`, which is appropriate only for local development.

```mermaid
flowchart LR
    Browser["Browser"]
    Vercel["Vercel\nTwiggy React/Vite frontend\nhttps://twiggy-avs.vercel.app"]
    DNS["api.arannav.me\nHTTPS API endpoint"]

    subgraph EC2["AWS EC2"]
        Caddy["Caddy\nHTTPS termination and reverse proxy"]

        subgraph Compose["Docker Compose"]
            FastAPI["Unified FastAPI application"]
            Genie["Genie LangGraph agent\n/api/chat SSE"]
            MCP["MCP Server\n/mcp"]
            PostgreSQL[("PostgreSQL\npersistent Docker volume")]
        end
    end

    Browser -->|"HTTPS GET/POST"| Vercel
    Browser -->|"VITE_API_BASE_URL\nHTTPS REST and SSE"| DNS
    DNS --> Caddy
    Caddy -->|"reverse_proxy\nHTTP app:8000"| FastAPI
    FastAPI --> Genie
    FastAPI --> MCP
    FastAPI -->|"SQLAlchemy 2"| PostgreSQL
    Genie -->|"LangGraph PostgreSQL checkpointer"| PostgreSQL
    MCP -->|"Bearer-forwarded Commerce REST calls"| FastAPI
```

### HTTPS and Caddy

Caddy serves as the HTTPS terminator for `api.arannav.me`. It proxies external HTTPS
traffic to the FastAPI container on the Compose network, where Uvicorn listens on port
8000. Caddy configuration is managed by [Caddyfile](Caddyfile), and the Caddy container
is mounted in [docker-compose.yml](docker-compose.yml). Caddy and Caddy volume state
are responsible for domain/TLS operation, while the repository does not include the
instance-level DNS or certificate provisioning details.

### CORS

FastAPI applies CORS from `CORS_ORIGINS` in [backend/app/core/config.py](backend/app/core/config.py).
The production backend configuration must include the Vercel origin
`https://twiggy-avs.vercel.app`, for example as the allowed origin entry. The frontend
origin is not treated as an authentication boundary: bearer JWT validation and
server-side resource ownership remain authoritative.

The production API should not use the local Vite origin as its sole CORS configuration.
The actual production allow-list is deployment-environment configuration and is not
hard-coded in source.

### Repository Docker Compose setup

The checked-in [docker-compose.yml](docker-compose.yml) represents the reusable
EC2-side application topology:

[docker-compose.yml](docker-compose.yml) defines:

- `postgres:16` for PostgreSQL;
- a FastAPI application built from [backend/Dockerfile](backend/Dockerfile);
- Caddy 2 as a reverse proxy and HTTPS terminator;
- persistent PostgreSQL and Caddy volumes.

The backend container runs migrations and seed on startup, then Uvicorn on port 8000
with one worker. PostgreSQL data is stored in `pgdata`.

[Caddyfile](Caddyfile) reverse-proxies public traffic to `app:8000`. The site address
is configurable through `SITE_ADDRESS`.

This differs from the browser-facing production layout in that Vercel does not run
from this Compose file and no frontend Docker service is included. The Vite frontend
is built and hosted independently on Vercel, while Vercel communicates directly with
the EC2 API domain.

### Environment responsibilities

Backend:

- `DB_RUNTIME_URL`;
- `DB_MIGRATION_URL`;
- `JWT_SECRET`;
- `CORS_ORIGINS`;
- dataset path;
- Genie provider keys and model names;
- MCP URL/resource/issuer settings;
- checkpointer and confirmation configuration.

Frontend:

- `VITE_API_BASE_URL`.

Compose:

- `POSTGRES_PASSWORD`;
- `SITE_ADDRESS`;
- backend/runtime database URLs.

Secrets must be supplied through platform environment variables or an untracked
backend `.env`; `.env` files are excluded by Git.

## 13. Local Development Setup

### Backend and unified server

```powershell
cd backend
Copy-Item .env.example .env
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
& .venv\Scripts\python.exe -m uvicorn app.main:app `
  --host 0.0.0.0 --port 8000 --workers 1
```

Configure a reachable PostgreSQL database and a JWT secret of at least 32 characters.
Run migrations and the seed explicitly if not using the Docker startup command:

```powershell
& .venv\Scripts\python.exe -m alembic upgrade head
& .venv\Scripts\python.exe -m app.seed
```

### Frontend

```powershell
cd frontend
npm install
npm run dev
```

The frontend default API origin is `http://localhost:8000`. Set
`VITE_API_BASE_URL` for another backend origin.

### Docker Compose

```powershell
docker compose up --build
```

Set `POSTGRES_PASSWORD` and `SITE_ADDRESS` through the shell or an untracked root
`.env`. The Compose file requires `POSTGRES_PASSWORD` even to calculate configuration.

### Tests

```powershell
cd backend
& .venv\Scripts\python.exe -m pytest -q
```

Database-backed tests require `TEST_DATABASE_URL`; unavailable PostgreSQL is skipped
rather than replaced by an alternate fake-commerce implementation.

## 14. Limitations & Future Improvements

The repository currently has the following genuine limitations:

1. The user's profile budget is stored, but it is not enforced by cart, preview, or
   place-order services. Natural-language budget constraints remain partly dependent
   on search/tool parameters and LLM reasoning.
2. The Docker Compose deployment contains backend, PostgreSQL, and Caddy but no
   frontend service; the production frontend is hosted separately on Vercel.
3. No Vercel project configuration file is committed, although the verified production
   frontend URL is documented in this architecture.
4. The frontend contains demo restaurant data and demo order data outside the
   authoritative API flow, although live catalog flows call the backend.
5. The standalone `genie/` and `mcp-server/` directories are rollback copies. The
   unified backend is the deployed implementation.
6. The latest 40/40 eval report used default `confirm_policy=never`; it validates
   behavior and confirmation gates but does not place orders for those cases.
7. Public `/api/eval/token` creates fresh identities without an application-level
   rate limit.
8. The production external LLM provider, provider availability, EC2 instance details,
   DNS provider state, and certificate lifecycle are operational configuration not
   fully stored in this repository.
9. No real payment, delivery-driver dispatch, inventory feed, or external restaurant
   integration is implemented.
10. MCP transport and tool behavior are implemented in code, but this architecture
    document does not claim external MCP-client execution unless separately verified.
