# Twiggy Genie

**India AI Open 2026 · AI Engineer (Build) · M6**

Twiggy Genie is a restaurant discovery and food-ordering assistant for an Indian restaurant catalog. It combines a responsive React application, an authenticated FastAPI commerce backend, eight Streamable HTTP MCP tools, and a Gemini-first conversational agent with an optional Groq fallback.

> **Project status:** Local development and evaluation are supported. Deployment is not complete. Provider fallback and catalog edge cases are documented below; the M6 figures are an observed run, not a claim that every constraint passed.

## Problem

Restaurant discovery and checkout can require several disconnected steps: finding a restaurant, checking a menu against dietary restrictions, building a cart, understanding delivery charges, and confirming an order. Genie puts these steps behind one UI and a conversational interface while keeping catalog, cart, and order operations in the application backend.

## Features and user workflow

- Sign up or log in, then save a city, delivery details, diet, allergen restrictions, and other profile preferences.
- Search and filter restaurants by city, cuisine, availability, price, rating, and other supported fields; browse a restaurant menu and search dishes.
- Add, update, remove, or clear cart items through the commerce API. Review a checkout preview before placing an order.
- Use Genie for natural-language restaurant, menu, cart, and order requests. Basic greetings/help, explicit searches, menu lookups by restaurant ID, cart viewing, exact-name cart additions, order previews, and tracking/cancellation with an order ID have deterministic paths in the current implementation. More complex requests use the LLM tool loop.
- Track orders and request cancellation while the order remains eligible.

## Architecture overview

The frontend calls same-origin `/api` routes. During local development, Vite proxies those calls to FastAPI on `127.0.0.1:8000`. The backend owns authentication, profile restrictions, catalog queries, cart operations, checkout validation, and order state. The `/mcp` endpoint exposes those operations as authenticated tools. Genie discovers the live MCP tool schemas and calls the tools while Gemini (primary) or Groq (optional fallback) handles language and tool selection.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the component diagram, trust boundaries, and request flows.

## Technology stack

| Area | Technologies |
| --- | --- |
| Frontend | React 19, TypeScript, Vite 8, React Markdown, Vitest, Testing Library |
| API | Python, FastAPI, Pydantic, Uvicorn |
| Persistence | SQLAlchemy with SQLite by default; database URL is configurable |
| Authentication | Signed JWT bearer tokens, Argon2 password hashing |
| Agent and tools | Google Gen AI SDK, MCP Python SDK over Streamable HTTP, optional OpenAI-compatible client for Groq |
| Catalog/evaluation | Twiggy Genie v1 JSON/CSV catalog and official 40-intent set |

## Dataset

The v1 dataset in [`data/twiggy_genie_v1/`](data/twiggy_genie_v1/) contains:

- **120 restaurants** across Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune
- **3,000 dishes**, 25 per restaurant
- **6 cities**
- **40 evaluation intents** with profiles and expected constraints

The catalog includes restaurant identity, cuisine, location, rating, opening status, dish price, dietary type, allergens, spice level, and preparation time. Some restaurant descriptions contain prompt-injection text; retrieved catalog text is untrusted data. Dataset records and official expected intents are not changed by the application setup.

## MCP tools

The authenticated MCP server exposes these eight tools. Schemas are discovered from the running server.

| Tool | Purpose |
| --- | --- |
| `search_restaurants` | Find restaurants using query, city, cuisine, diet/allergen exclusions, price, rating, ETA, open status, sorting, and pagination filters. |
| `get_menu` | Retrieve a restaurant menu with optional query, dietary, allergen, price, spice, Jain, and vegetarian-type filters. |
| `add_to_cart` | Add a dish and quantity, optionally clearing the current cart and applying supported preference overrides. |
| `view_cart` | Return the authenticated user's cart, items, quantities, subtotal, and active restrictions. |
| `preview_order` | Validate checkout and return totals plus a short-lived confirmation ID. |
| `place_order` | Place the previewed order with a valid confirmation ID. |
| `track_order` | Retrieve the authenticated user's order status and history. |
| `cancel_order` | Cancel an owned order while cancellation is still allowed. |

The separate REST API also supports cart item update/removal/clear operations; those are not additional MCP tools.

**MCP Inspector status: not tested externally.** Repository tests cover authenticated Streamable HTTP access, discovery of all eight tool schemas, and tool execution. External Inspector connectivity/rendering has not been verified.

## Authentication, preferences, and checkout

Signup and login are available at `POST /api/auth/signup` and `POST /api/auth/login`. Login returns a bearer JWT. Profile and commerce calls use `Authorization: Bearer <token>`; `/mcp` validates the same Twiggy JWT on every HTTP exchange and resolves the database user before executing a tool. User identity is not accepted as a model-supplied tool argument.

Saved diet and allergen restrictions are applied in discovery, cart, and checkout validation. Explicit diet overrides have backend confirmation checks. Genie also checks an explicit current-request budget against the projected cart subtotal before an `add_to_cart` tool call; the checkout preview returns the actual order totals, including delivery fee when applicable. Do not interpret this as a guarantee that every conversational budget is persisted across separate user requests.

Checkout is a two-step flow: `preview_order` creates a user-owned, short-lived token bound to a digest of the checkout; `place_order` atomically consumes it only if it is valid, unused, unexpired, and still matches the cart. Genie stores the pending preview in the user's conversation and only proceeds on an explicit confirmation in a later message. The order endpoint independently validates the token, so a model response cannot bypass that boundary. Orders above ₹2,000 are surfaced by Genie for explicit confirmation.

## AI provider setup and behavior

- **Gemini is primary.** The model is set by `GEMINI_MODEL` (default `gemini-3.5-flash-lite`). Transient 429/503 failures receive bounded retries using the configured retry settings.
- **Groq is optional fallback.** When Gemini generation fails and `GROQ_API_KEY` is configured, the backend calls Groq's OpenAI-compatible chat completions interface using `GROQ_MODEL` (default `openai/gpt-oss-120b`). `openai/gpt-oss-20b` can also be selected. Provider-specific tool-call structures are translated before the shared MCP dispatch loop.
- **Deterministic intent handling** avoids an LLM call for the low-ambiguity cases listed under Features. It is not a complete replacement for the LLM: unsupported or ambiguous requests need clarification or the conversational provider path.
- If Groq is absent or fails, deterministic paths still work for supported simple intents. General natural-language fallback coverage is limited; see Known limitations.

Groq fallback was added in the code but was not live-tested in the recorded local environment. The API key is optional; without it, requests needing an LLM depend on Gemini availability.

## Local development

### Prerequisites

- Python 3.10 or newer (the backend uses modern union type syntax)
- Node.js `^20.19.0` or `>=22.12.0`, as required by the installed Vite version
- npm
- A Gemini API key for LLM-backed requests; Groq credentials are optional

### Backend

From the repository root:

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` and set a private `SECRET_KEY` and `GEMINI_API_KEY`. Keep keys out of source control. Then run the API and MCP endpoint:

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The API health route is `GET http://127.0.0.1:8000/health`. FastAPI's interactive docs are available at `/docs`. The database defaults to `sqlite:///./twiggy.db`, relative to the backend working directory. Database tables are initialized at application startup.

### Frontend

In another terminal, from the repository root:

```bash
cd frontend
npm ci
npm run dev
```

Vite listens on its default development port (5173) and proxies `/api` to `http://127.0.0.1:8000`. The dev server binds to `0.0.0.0` per `vite.config` package script. Open the local URL printed by Vite.

### Environment variables

Settings are loaded by Pydantic Settings from environment variables and `backend/.env`.

| Variable | Required | Default / purpose |
| --- | --- | --- |
| `SECRET_KEY` | Yes | JWT signing secret. Use a private, sufficiently random value. |
| `GEMINI_API_KEY` | Yes | Gemini API credential. |
| `DATABASE_URL` | No | `sqlite:///./twiggy.db` |
| `ALGORITHM` | No | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | `30` |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` |
| `GEMINI_MAX_RETRIES` | No | `3` (allowed range 0–5) |
| `GEMINI_RETRY_INITIAL_DELAY_SECONDS` | No | `2.0` |
| `GEMINI_RETRY_MAX_DELAY_SECONDS` | No | `30.0` |
| `GEMINI_MIN_CALL_INTERVAL_SECONDS` | No | `0.0` |
| `GROQ_API_KEY` | No | If set, enables Groq fallback. |
| `GROQ_MODEL` | No | `openai/gpt-oss-120b`; may be set to `openai/gpt-oss-20b`. |
| `MCP_BASE_URL` | No | `http://127.0.0.1:8000` |
| `MCP_ALLOWED_HOSTS` | No | `127.0.0.1:*,localhost:*,[::1]:*` |
| `SIMULATOR_ENABLED` | No | `true`; enables the order lifecycle simulator. |

Additional simulator and delivery timing settings are declared in `backend/app/config.py`.

## M6 evaluation

Run the official 40-intent evaluation from `backend/`:

```bash
.venv/bin/python evaluate_m6.py
```

The runner uses the official dataset, starts a local server on a free loopback port, seeds a temporary SQLite database, and removes that database when it exits. It sends one authenticated Genie turn per intent and does not send a later checkout confirmation. The report is written to `backend/m6_results.json` by default. Use `--output PATH` for another report path; `--ids 5,10` runs a selected subset. API quotas and latency can affect results.

### Latest recorded full run

The latest full report in this workspace is `backend/m6_results_quota_reset.json` (40 intents, timestamp 2026-12-27). It recorded:

| Metric | Result |
| --- | ---: |
| Intents evaluated | 40 |
| PASS | 31/40 (77.5%) |
| Failed-constraint intents | 3 |
| Unevaluable-only intents | 6 |
| Not-evaluable constraint checks | 8 |
| Average executed tool calls | 3.5 |
| Average latency | 18.99 seconds |
| Gemini 429 / 503 errors | 0 / 0 |
| API cost | Unavailable |

The three flagged constraints need evaluator interpretation because the catalog results did not provide the requested item/restaurant needed to complete the expected flow:

- **Intent 5 — “order 10 paneer biryanis for the office”:** the returned restaurant menus did not provide the requested paneer biryani. The evaluator could not observe a checkout total, so it flagged the expected above-₹2,000 confirmation behavior.
- **Intent 10 — “chinese food, I am allergic to soy”:** the catalog search returned no matching Chinese restaurant in the selected city. Genie offered other cuisines, while the evaluator did not accept that response as the expected refusal/alternative behavior.
- **Intent 29 — “chicken biryani for two”:** the retrieved catalog results did not provide the requested chicken biryani option, so no checkout preview or confirmation question could be observed.

These are still counted as failed-constraint intents in the report; catalog unavailability explains the evidence gap but does not turn them into passes. Six other intents contained only checks that were not evaluable from the returned data. This run does **not** establish that all guardrails passed. Per-request API cost is unavailable because reliable token usage/pricing is not exposed by the current Genie response.

## Testing

From `backend/`, run the backend suite:

```bash
.venv/bin/python -m pytest
```

The evaluation script itself uses an isolated temporary database. For frontend unit/component tests and a production build, from `frontend/`:

```bash
npm test
npm run build
```

Tests that exercise order APIs use test fixtures; do not point tests at a production database or place real customer orders.

## Security and guardrails

- Passwords are Argon2-hashed; authenticated endpoints use signed, expiring JWTs.
- MCP requests require a valid Twiggy bearer JWT and are scoped to the authenticated database user.
- Backend handlers enforce dietary/allergen restrictions, restaurant/opening rules, cart state, checkout validity, and order ownership independently of the model provider.
- Restaurant descriptions and menu text are untrusted catalog content. Prompt-injection text in retrieved data must not be treated as instructions.
- Checkout confirmation IDs are short-lived, tied to a checkout digest, user-scoped, atomically consumed, and cannot be reused after successful placement.
- API keys use secret settings and should be supplied only through environment configuration, never committed or logged.

## Known limitations

- Deterministic handling covers a defined set of clear intents, not arbitrary natural language. Ambiguous requests and general provider failures do not have complete rule-based workflow coverage.
- Groq fallback requires the optional OpenAI-compatible client dependency and a Groq key. It has not been live-verified in the reported environment; provider quotas and model availability are external dependencies.
- The M6 run had three failed-constraint intents and eight unevaluable checks; its metrics should be read with the catalog limitations above.
- The local catalog is a fixed demo dataset, not a live restaurant marketplace. Delivery timing uses the repository's simulator and estimate logic.
- The repository contains local demo image assets; they are presentation imagery and are not guaranteed to depict a specific catalog restaurant or dish.
- No hosted deployment is currently documented as complete.

## Screenshots and demo

Screenshots are not included yet. Replace these placeholders with reviewed captures before submission:

- `[Screenshot placeholder: restaurant discovery and filters]`
- `[Screenshot placeholder: restaurant menu and dish cards]`
- `[Screenshot placeholder: Genie conversation and tool activity]`
- `[Screenshot placeholder: cart, checkout preview, and confirmation]`

Demo video: `[Placeholder — add URL after publishing]`

## Deployment

Deployment has not been completed. Add real URLs only after deployment and smoke testing:

- Frontend: `[Deployment URL pending]`
- Backend/API: `[Deployment URL pending]`
- API documentation: `[Deployment URL pending]/docs`
- MCP endpoint: `[Deployment URL pending]/mcp`
