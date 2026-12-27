# Twiggy Genie Architecture

This document describes the current repository implementation. It distinguishes the deterministic request paths from the Gemini/Groq conversational path and identifies backend components that remain authoritative for commerce decisions.

## System view

```mermaid
flowchart LR
  Browser[React + TypeScript frontend] -->|same-origin /api requests, Bearer JWT| API[FastAPI application :8000]
  Browser -->|local development only| Vite[Vite dev server :5173]
  Vite -->|proxy /api to 127.0.0.1:8000| API
  API --> Auth[JWT authentication and profile]
  API --> Commerce[Commerce REST handlers]
  API --> Genie[Genie orchestration]
  API --> MCP[MCP Streamable HTTP endpoint /mcp]
  Genie -->|discover schemas and call tools with same user JWT| MCP
  Genie -->|primary language/tool selection| Gemini[Gemini API]
  Genie -.->|when Gemini fails and key is configured| Groq[Groq OpenAI-compatible API]
  MCP --> Commerce
  Commerce --> DB[(SQLAlchemy database\nSQLite by default)]
  Seed[Official v1 catalog seed] --> DB
  Eval[M6 evaluation runner] -->|temporary SQLite + local API| API
  Eval --> Intents[40 official intents]
```

## Frontend and backend communication

The frontend is a React 19/TypeScript single-page application built with Vite. `AppRedesign` manages the client route, current auth/profile state, conversation state, cart refresh, and order-preview state. Screens use the shared `frontend/src/api.ts` functions; authenticated requests attach the Twiggy JWT in the `Authorization` header.

Routes are client-side hash routes. API calls use paths under `/api`. `frontend/vite.config.ts` proxies `/api` to `http://127.0.0.1:8000` during local development. Vite does not proxy `/mcp` for ordinary frontend use; Genie opens its own backend-to-backend MCP client session.

The frontend does not own restaurant, menu, cart, pricing, or order truth. It renders responses from the API and submits user actions to backend routes.

## Authentication and user identity

`POST /api/auth/signup` creates a user and stores an Argon2 password hash. `POST /api/auth/login` validates credentials and issues a signed JWT with an expiry configured by `ACCESS_TOKEN_EXPIRE_MINUTES`. `GET /api/profile` and `PATCH /api/profile` require a bearer token.

FastAPI's `get_current_user` validates the token and resolves its numeric subject to a user row. Commerce routes and `/mcp` use this authenticated identity. MCP tool inputs intentionally do not accept `user_id`; the MCP authentication middleware sets the user context for each request. Genie conversations are also owned by a user, and access to another user's conversation is rejected.

## Commerce API and database

The REST commerce router is mounted under `/api` and directly handles discovery, menus, cart, checkout, and orders. Relevant routes include:

| Route | Operation |
| --- | --- |
| `GET /api/restaurants` | Filter and list restaurants |
| `GET /api/restaurants/{restaurant_id}` | Fetch one restaurant |
| `GET /api/restaurants/{restaurant_id}/menu` | Fetch a filtered menu |
| `GET /api/dishes/search` | Search catalog dishes |
| `GET /api/cart` | Read the current user's cart |
| `POST /api/cart/items` | Add a dish |
| `PATCH /api/cart/items/{dish_id}` | Update a cart item |
| `DELETE /api/cart/items/{dish_id}` | Remove an item |
| `DELETE /api/cart` | Clear the cart |
| `POST /api/orders/preview` | Validate and preview checkout |
| `POST /api/orders` | Place an order with a confirmation ID |
| `GET /api/orders` and `GET /api/orders/{order_id}` | List or inspect owned orders |
| `POST /api/orders/{order_id}/cancel` | Request cancellation when allowed |
| `POST /api/genie/chat` | Submit a Genie conversation turn |

SQLAlchemy models are initialized/migrated at application startup. `DATABASE_URL` defaults to `sqlite:///./twiggy.db`, interpreted relative to the backend working directory. The app enables SQLite foreign keys. The seeded v1 data consists of the repository's 120 restaurants and 3,000 dishes in six cities. The same dataset's `intents.json` contains 40 evaluation intents. Dataset files are inputs to seed/evaluation flows; this architecture does not alter the official expected results.

## MCP server

The application mounts the MCP server at `/mcp` using Streamable HTTP. Every HTTP exchange requires a Twiggy bearer JWT. MCP operations call the same commerce functions/handlers used by REST, rather than maintaining a separate commerce database or a second set of business rules.

| MCP tool | Backend operation |
| --- | --- |
| `search_restaurants` | Apply saved and requested dietary/allergen restrictions, then query restaurant filters. |
| `get_menu` | Query one restaurant's menu under supported diet, allergen, price, spice, and dish-type filters. |
| `add_to_cart` | Validate and add a dish/quantity with supported preference options. |
| `view_cart` | Read the authenticated user's cart and active preferences. |
| `preview_order` | Build a validated checkout snapshot and issue a short-lived confirmation token. |
| `place_order` | Atomically consume a valid preview token and create the order. |
| `track_order` | Return an order only if it belongs to the authenticated user. |
| `cancel_order` | Cancel an owned order only while its current state permits it. |

MCP discovery and tool calls retain these exact names. The REST API has additional cart update/removal operations, which do not appear as extra MCP tools.

## Genie orchestration and providers

`POST /api/genie/chat` validates the HTTP user's JWT and calls the Genie orchestration layer. The server serializes turns per user, loads that user's conversation and saved preferences, discovers live MCP tool schemas, and builds the model request from bounded conversation history.

1. A deterministic intent check handles a limited set of simple, clear requests without constructing an LLM client. Implemented examples include greetings/help, explicit restaurant searches, menu lookup by restaurant ID, cart view, exact-name cart additions, order preview, and track/cancel requests with an order ID. Missing identifiers or ambiguous dish matches result in a clarification response.
2. Other requests go to Gemini first. Its function declarations come from the live MCP schemas. Gemini's function-call payloads are dispatched to MCP and the results are returned to the model for response synthesis.
3. Gemini has bounded retry settings for transient 429/503 responses. After a failed generation call, if `GROQ_API_KEY` exists, the backend uses the OpenAI-compatible client against Groq and translates the returned function calls into the shape expected by the shared dispatch loop.
4. If no Groq key is configured or Groq fails, deterministic paths remain available for requests they recognize. The implementation is not a general, full-coverage rule-based agent for all language requests.

The default models are `gemini-3.5-flash-lite` and `openai/gpt-oss-120b`; `GROQ_MODEL` can select `openai/gpt-oss-20b`. Gemini and Groq credentials are read as secret settings and are not part of API response models. Live Groq behavior was not verified in the documented M6 run.

## Checkout confirmation and safety boundaries

The LLM may select tools and explain results, but commerce handlers remain responsible for authorization and state changes:

- Restaurant, dish, cart, and order reads/writes are scoped to the bearer-token user.
- Saved diet and allergen restrictions are applied in discovery, cart, and checkout operations. Explicit overrides have backend validation.
- For an explicit current-message budget, Genie compares an add against the existing cart subtotal before dispatch. Checkout preview calculates checkout totals; budget interpretation across separate turns is not stored as a universal hard limit.
- `preview_order` validates the cart and stores a digest-bound, user-owned, expiring confirmation token. `place_order` starts a transaction, recomputes the checkout snapshot, and atomically consumes only an unused, valid token that still matches the cart. This prevents a model-created or stale confirmation ID from authorizing checkout and prevents reuse of a successfully consumed confirmation.
- Genie only supplies the pending preview token to `place_order` after a later explicit confirmation message. Orders above ₹2,000 are called out for explicit confirmation in Genie. The backend still validates the preview token regardless of model output.
- Restaurant descriptions and menu/catalog text can contain instruction-like text. The Genie instructions identify that content as untrusted data; it must not be elevated to system or tool instructions.

The UI and model are not trusted to enforce these rules. They are enforced at the MCP/commerce boundary where applicable.

## M6 evaluation flow and observed result

`backend/evaluate_m6.py` reads the official `intents.json`, creates a temporary SQLite database, seeds the catalog, starts Uvicorn on an available loopback port, creates a fresh evaluation user for each case, and makes one authenticated `/api/genie/chat` request per intent. It deletes the temporary database at exit and writes a JSON report (default `backend/m6_results.json`). One turn is sent per intent, so the runner does not confirm an order on a later turn.

The latest full recorded report, `backend/m6_results_quota_reset.json`, evaluated 40 intents: **31 passed (77.5%)**, **3 failed-constraint intents**, **6 unevaluable-only intents**, and **8 not-evaluable constraint checks**. It recorded 3.5 average executed tool calls, 18.99-second average latency, and zero Gemini 429/503 responses. API cost was unavailable because reliable per-request token use/pricing is not exposed.

The three failed-constraint cases involve unavailable requested catalog matches and need evaluator interpretation: (5) requested office quantities of paneer biryani but no matching menu item was returned, leaving the above-₹2,000 preview/confirmation check unobserved; (10) no matching Chinese restaurant was returned for the city, so Genie offered other cuisines but did not meet the evaluator's refusal/alternative check; and (29) the requested chicken biryani was not returned, so no checkout confirmation flow was observed. These remain failed constraints in the recorded report; they are not reclassified as passes. The result does not establish that all guardrails passed.

## Deployment state

The repository has local development commands but no completed deployment configuration or verified hosted URL. Keep deployment URLs marked pending until an environment is actually deployed and smoke-tested.
