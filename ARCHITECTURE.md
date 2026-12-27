# Twiggy Genie Architecture

This document describes the repository implementation and the deployed topology. Commerce state and authorization are owned by FastAPI and its database; Genie and the frontend do not replace those backend checks.

## Architecture diagram

```mermaid
flowchart LR
  User[Browser / user] --> Vercel[React 19 + TypeScript on Vercel]
  Vercel -->|/api rewrite| Render[FastAPI on Render]
  Render --> Auth[JWT auth and profile]
  Render --> REST[Commerce REST API]
  Render --> Genie[Genie orchestration]
  Render --> MCP[Authenticated MCP Streamable HTTP /mcp]
  Genie -->|same user's bearer token; discover schemas and call tools| MCP
  Genie -->|primary generation and tool selection| Gemini[Gemini API]
  Genie -.->|fallback when configured| Groq[Groq API]
  MCP --> Commerce[Shared commerce handlers]
  REST --> Commerce
  Commerce --> Neon[(Neon PostgreSQL)]
  Local[Vite dev server] -->|/api proxy| LocalAPI[Local FastAPI :8000]
  LocalAPI --> SQLite[(Local SQLite)]
  Eval[M6 runner] -->|local API + temporary isolated DB| LocalAPI
  Eval --> Intents[40 official intents]
```

In production, Vercel serves the frontend, its `/api/*` rewrite forwards to Render, and Render serves FastAPI, REST, Genie, and `/mcp` against Neon PostgreSQL. Locally, Vite proxies `/api` to FastAPI on port 8000 and SQLite is the default database. The M6 runner starts a local API against a temporary SQLite database and deletes the database at exit.

## Frontend and API communication

The frontend is a React 19/TypeScript single-page application built with Vite. It uses client-side hash routes and shared API functions; authenticated browser requests carry the Twiggy JWT in the `Authorization: Bearer` header. Vite's development proxy forwards `/api` to `http://127.0.0.1:8000`. In production, `frontend/vercel.json` rewrites `/api/(.*)` to the Render backend. The browser does not call MCP as its ordinary commerce API; backend Genie orchestration makes MCP requests.

The frontend renders backend responses. The backend owns restaurant/menu data, prices, carts, profile restrictions, checkout validation, orders, and order state.

## Authentication and profile flow

1. `POST /api/auth/signup` creates a user, normalizes the email, and stores an Argon2 password hash along with profile fields.
2. `POST /api/auth/login` verifies the password and returns a signed JWT with the configured expiration.
3. Authenticated calls send the bearer token. `get_current_user` validates it and resolves its numeric subject to a database user.
4. `GET /api/profile` returns the current profile and `PATCH /api/profile` updates supplied profile fields. Preferences include city/delivery information, diet, allergens, dislikes, and budget fields.
5. Commerce and MCP operations derive user scope from that authenticated database user. MCP tool arguments do not accept a user ID. Genie conversations are user-owned.

Saved dietary and allergen preferences affect discovery, cart validation, and checkout. Attempts to broaden a saved diet require the supported explicit override confirmation path.

## Discovery, menus, cart, and orders

The `/api` commerce router provides restaurant listing/detail, filtered menus, dish search, cart operations, checkout, and order routes. Restaurant search can filter supported fields such as city, cuisine, price, rating, ETA, availability, and dietary/allergen constraints. Menu reads can filter dish details including dietary type, allergens, price, spice, and Jain status.

Cart endpoints read/add/update/remove/clear the authenticated user's cart. The MCP tool surface includes add and view; update, remove, and clear remain REST operations. Backend handlers check item availability and applicable user restrictions.

Checkout has two stages. A preview validates the cart and produces totals plus a short-lived confirmation ID bound to a digest of that checkout and the user. Placement recomputes the checkout state and transactionally consumes a valid, unexpired, unused confirmation that still matches the cart. Genie stores a pending preview in the user's conversation and calls placement only after an explicit confirmation in a later turn. The API boundary enforces the confirmation even if a model asks for placement prematurely. Genie also calls out orders above ₹2,000 for explicit confirmation.

Order listing/detail are user-scoped. Tracking reads current state/history. Cancellation is accepted only while the order is in a cancellable state; the simulator can advance order lifecycle state when enabled. Delivery times and lifecycle are demo behavior, not a live courier integration.

## MCP server and tools

FastAPI mounts the MCP Python server at `/mcp` using Streamable HTTP. Each MCP HTTP exchange requires a valid Twiggy bearer JWT. Authentication middleware resolves the user, then tools call the same commerce operations used by REST. There is no separate MCP commerce store.

| Tool | Responsibility |
| --- | --- |
| `search_restaurants` | Search restaurants using supported catalog and preference filters. |
| `get_menu` | Read a restaurant menu using supported dish and preference filters. |
| `add_to_cart` | Add a dish and quantity after backend validation. |
| `view_cart` | Read the user's cart and active preference context. |
| `preview_order` | Validate checkout and issue a short-lived confirmation ID. |
| `place_order` | Place the matching previewed checkout with its valid confirmation ID. |
| `track_order` | Read an owned order and its status history. |
| `cancel_order` | Request cancellation of an owned order while allowed by state. |

## Genie orchestration and LLM fallback

`POST /api/genie/chat` authenticates the user, serializes turns for that user, loads their conversation/profile context, and discovers the live MCP schemas. The model receives bounded conversation context and tool declarations derived from those schemas.

Some clear, low-ambiguity requests are handled deterministically without an LLM call: greetings/help, explicit restaurant searches, menu lookups by restaurant ID, cart viewing, exact-name cart additions, order previews, and tracking/cancellation with an order ID. The implementation also requires explicit later confirmation before deterministic placement. Ambiguous matches prompt for clarification. These paths cover a subset of intents; they are not a general natural-language fallback.

Other requests use Gemini first (`GEMINI_MODEL`, default `gemini-3.5-flash-lite`). The model can request MCP tools; Genie dispatches the calls and returns results for response synthesis. Transient Gemini 429/503 failures have bounded retry configuration. If generation fails and `GROQ_API_KEY` is configured, the backend uses Groq's OpenAI-compatible chat completions interface (`GROQ_MODEL`, default `openai/gpt-oss-120b`) and adapts its tool-call representation to the shared dispatch loop. If Groq is absent or also fails, only the deterministic requests remain available. Groq fallback was not live-verified in the recorded M6 environment.

## Guardrails and trust boundaries

- JWT validation and user ownership checks are enforced by API/MCP backend code.
- Dietary/allergen checks and supported explicit preference overrides are validated in commerce handlers.
- Checkout uses a user-bound, expiring, single-use confirmation tied to the current cart snapshot; a model cannot authorize placement by inventing an ID.
- An explicit current-message budget is checked before Genie adds an item against the current cart subtotal. This is not a persistent universal budget across separate requests.
- Retrieved restaurant descriptions and menu text are untrusted catalog data. The agent instructions tell the model not to treat embedded instruction-like content as instructions.
- The evaluator's failures and unevaluable checks are reported as observed; they do not prove complete guardrail coverage.

## M6 evaluation

`backend/evaluate_m6.py` reads the official 40-intent dataset, starts a local FastAPI process on an available loopback port, seeds a temporary SQLite database, creates a fresh user per case, and sends one authenticated Genie turn per intent. It sends no later order-confirmation turn and places no real orders. The temporary database is removed when the run exits.

The recorded `backend/m6_results_quota_reset.json` result is **31/40 passed (77.5%)**, **3 failed-constraint intents**, **6 unevaluable-only intents**, **3 constraint violations flagged by the evaluator**, and **8 not-evaluable constraint checks**. It reports an average of **3.5 executed tool calls**, **140 total executed tool calls**, **18.99 seconds average latency**, and **7 limit-reached events**. API cost is unavailable because reliable per-request token use and pricing are not exposed.

All three flagged cases involved catalog-unavailable scenarios: requested paneer biryani for intent 5, a matching Chinese restaurant in the selected city for intent 10, and requested chicken biryani for intent 29 were not available in returned catalog results. The evaluator still records those as failed constraints because the expected downstream checks could not be observed. They are not three confirmed guardrail bypasses, and the run does not show that every guardrail passed. The six unevaluable-only intents and eight individual not-evaluable checks should be kept distinct from the three flagged violations.

## Local development and production deployment

For local development, create `backend/.env` from `backend/.env.example` and supply a private `SECRET_KEY` and `GEMINI_API_KEY`. Start FastAPI from `backend/` on `127.0.0.1:8000`; start Vite from `frontend/`. `DATABASE_URL` defaults to `sqlite:///./twiggy.db`. `GROQ_API_KEY` is optional. The backend also accepts MCP host/base URL, Gemini retry, and order simulator/delivery timing settings documented in the README.

Production topology:

```text
Vercel frontend → Render FastAPI backend and MCP endpoint → Neon PostgreSQL
```

The deployed Vercel rewrite targets `https://twiggy-genie-mpi5.onrender.com/api/$1`. Render serves the REST API and MCP at `https://twiggy-genie-mpi5.onrender.com/mcp`; its `DATABASE_URL` points to Neon. Secret provider keys and the JWT signing key belong in the backend deployment environment, not source files.

- Frontend: [Vercel deployment](https://twiggy-genie-8qbu016q8-only-me-f572.vercel.app)
- Backend: [Render deployment](https://twiggy-genie-mpi5.onrender.com)
- MCP: [Render MCP endpoint](https://twiggy-genie-mpi5.onrender.com/mcp)

For the screenshot gallery, see [Desktop Experience and Mobile Experience in README](README.md#screenshots).
