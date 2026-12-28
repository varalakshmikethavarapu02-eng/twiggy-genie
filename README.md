# Twiggy Genie

**India AI Open 2026 · AI Engineer (Build) · M6**

Twiggy Genie is a restaurant discovery and food-ordering application for a fixed Indian restaurant catalog. It pairs a responsive React frontend with an authenticated FastAPI backend, a conversational Genie assistant, and eight authenticated MCP tools.

## Live project

- **Frontend:** [twiggy-genie-ldatzwwmd-only-me-f572.vercel.app](https://twiggy-genie-ldatzwwmd-only-me-f572.vercel.app/)
- **Backend/API:** [twiggy-genie-mpi5.onrender.com](https://twiggy-genie-mpi5.onrender.com)
- **MCP endpoint:** [twiggy-genie-mpi5.onrender.com/mcp](https://twiggy-genie-mpi5.onrender.com/mcp)
- **GitHub (`dev` branch):** [varalakshmikethavarapu02-eng/twiggy-genie/tree/dev](https://github.com/varalakshmikethavarapu02-eng/twiggy-genie/tree/dev)

The Vercel frontend rewrites `/api/*` requests to the Render backend. The backend serves both the REST API and MCP endpoint and uses Neon PostgreSQL in the deployed architecture.

## Features

- Create an account, log in, and save city, delivery, diet, allergen, and other profile preferences.
- Discover and filter restaurants, browse menus, and search dishes in the included catalog.
- Build and review a cart, preview checkout totals, place confirmed orders, track status, and request cancellation while eligible.
- Ask Genie for help with restaurant, menu, cart, and order tasks. Implemented simple intents use deterministic handling; other supported conversational requests use the Gemini-first tool loop with optional Groq fallback.
- Use the same backend commerce rules from the web API and authenticated MCP tools.

## Technology stack

| Area | Technologies |
| --- | --- |
| Frontend | React 19, TypeScript, Vite 8, React Markdown |
| Backend/API | Python, FastAPI, Pydantic, Uvicorn, SQLAlchemy |
| Database | SQLite for local development and isolated evaluation; Neon PostgreSQL for deployment |
| Authentication | Signed JWT bearer tokens, Argon2 password hashing |
| Genie/LLM | Google Gen AI SDK (Gemini primary), optional OpenAI-compatible Groq client |
| Tool integration | MCP Python SDK over Streamable HTTP |

## Dataset and intent coverage

The v1 dataset in [`data/twiggy_genie_v1/`](data/twiggy_genie_v1/) contains **120 restaurants**, **3,000 dishes**, and **6 cities**: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune. Its official evaluation set contains **40 intents**. This is a fixed demo catalog, not a live restaurant marketplace.

## MCP tools

The authenticated MCP endpoint at `/mcp` exposes these eight tools. Tool identity is derived from the bearer token, not a model-supplied user ID.

| Tool | Description |
| --- | --- |
| `search_restaurants` | Find restaurants with supported city, cuisine, price, rating, ETA, availability, diet, and allergen filters. |
| `get_menu` | Read a restaurant menu with supported dish, dietary, allergen, price, spice, and type filters. |
| `add_to_cart` | Add a dish and quantity, subject to backend cart and preference checks. |
| `view_cart` | Read cart items, quantities, subtotal, and active preferences. |
| `preview_order` | Validate checkout and return totals with a short-lived confirmation ID. |
| `place_order` | Place the previewed order using a valid confirmation ID. |
| `track_order` | Read the authenticated user's order status and history. |
| `cancel_order` | Request cancellation of an owned order while its state allows it. |

The REST API additionally supports cart item updates, removal, and clearing.

## Local development

### Prerequisites

- Python 3.10 or newer
- Node.js `^20.19.0` or `>=22.12.0` and npm
- A Gemini API key for LLM-backed requests. Groq is optional.

### Backend

From the repository root:

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` with private values. The application requires `SECRET_KEY` and `GEMINI_API_KEY`; use placeholders in shared examples and never commit secrets. Start FastAPI, REST, Genie, and MCP together:

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The health endpoint is `http://127.0.0.1:8000/health`; interactive API docs are at `/docs`; MCP is at `/mcp`. By default, the local database is `sqlite:///./twiggy.db` relative to `backend/`.

### Frontend

In a second terminal, from the repository root:

```bash
cd frontend
npm ci
npm run dev
```

Vite prints the local URL and proxies `/api` to `http://127.0.0.1:8000`.

### Backend environment variables

Settings are read from environment variables and `backend/.env`. `SECRET_KEY` and `GEMINI_API_KEY` have no usable defaults and are required. Replace every `<...>` placeholder with a private value.

| Variable | Required | Default / use |
| --- | --- | --- |
| `SECRET_KEY` | Yes | JWT signing secret; set a long random value. |
| `GEMINI_API_KEY` | Yes | Gemini credential for LLM-backed requests. |
| `DATABASE_URL` | No | `sqlite:///./twiggy.db`; set the deployed Neon PostgreSQL connection string in production. |
| `ALGORITHM` | No | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | `30` |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` |
| `GEMINI_MAX_RETRIES` | No | `3` (range 0–5) |
| `GEMINI_RETRY_INITIAL_DELAY_SECONDS` | No | `2.0` |
| `GEMINI_RETRY_MAX_DELAY_SECONDS` | No | `30.0` |
| `GEMINI_MIN_CALL_INTERVAL_SECONDS` | No | `0.0` |
| `GROQ_API_KEY` | No | Unset disables Groq fallback. |
| `GROQ_MODEL` | No | `openai/gpt-oss-120b` |
| `MCP_BASE_URL` | No | `http://127.0.0.1:8000` |
| `MCP_ALLOWED_HOSTS` | No | `127.0.0.1:*,localhost:*,[::1]:*` |
| `SIMULATOR_ENABLED` | No | `true`; enables the order lifecycle simulator. |
| `SIMULATOR_TICK_SECONDS` | No | `2.0` |
| `SIMULATOR_STEP_SECONDS` | No | `10.0` |
| `AVERAGE_DELIVERY_SPEED_KMH` | No | `20.0` |
| `MIN_TRAVEL_MINUTES` | No | `5` |

## Deployment architecture

```text
Browser → Vercel frontend → Render FastAPI backend / MCP → Neon PostgreSQL
```

The Vercel rewrite sends frontend `/api/*` calls to Render. Genie runs on the backend and calls its authenticated Streamable HTTP MCP endpoint for commerce tools. The production backend connects to Neon using `DATABASE_URL`. Local development and the M6 evaluation use SQLite; the evaluation database is temporary and isolated.

## M6 evaluation

The recorded full run is [`backend/m6_results_quota_reset.json`](backend/m6_results_quota_reset.json), dated 2026-12-27. It ran one authenticated Genie turn for each of the 40 official intents using an isolated temporary SQLite database that was deleted at exit. **No real orders were placed.**

| Measure | Recorded result |
| --- | ---: |
| Passed | **31/40 (77.5%)** |
| Failed-constraint intents | 3 |
| Unevaluable-only intents | 6 |
| Constraint violations flagged by evaluator | 3 |
| Not-evaluable constraint checks | 8 |
| Average executed tool calls | 3.5 |
| Total executed tool calls | 140 |
| Average latency | 18.99 seconds |
| Limit-reached events | 7 |
| API cost | Unavailable |

The three flagged cases involved catalog-unavailable scenarios: intent 5 could not find the requested paneer biryani to reach the high-value checkout check; intent 10 did not get a matching Chinese restaurant in the selected city for the soy-allergy request; and intent 29 could not find the requested chicken biryani to reach checkout. They remain evaluator failures, but the evidence does not establish three confirmed guardrail bypasses. The run does not show that every guardrail passed. Six intents had only checks the evaluator could not assess. API cost was unavailable because reliable per-request token use and pricing were not exposed.

## Limitations

- The catalog is a fixed demo dataset. Restaurant availability, delivery estimates, and order progression are simulated or derived from stored demo data.
- Deterministic Genie handling covers specific clear intents, not arbitrary language. Other requests depend on the LLM/tool loop and provider availability.
- Groq fallback is optional and was not live-verified in the recorded M6 environment.
- M6 measured 77.5% passing, with three failed-constraint intents, six unevaluable-only intents, eight unevaluable checks, and seven limit-reached events. Interpret it as one observed evaluation run, not proof of complete guardrail coverage.
- The dataset can contain instruction-like restaurant descriptions; catalog text is untrusted input.

## Testing

These are local verification commands. Run each command from the indicated directory; they are documented here and have not been run as part of this README update.

Backend, from `backend/`:

```bash
.venv/bin/python -m pytest
```

Frontend, from `frontend/`:

```bash
npm test
npm run build
```

## Screenshots

### Desktop Experience

| Feature | Preview |
| --- | --- |
| Genie confirmation conversation | <img src="docs/screenshots/desktop_view/genie_confirmation.png" alt="Genie confirmation conversation" width="480"> |
| Order tracking and status | <img src="docs/screenshots/desktop_view/track_order.png" alt="Order tracking and status" width="480"> |
| Restaurant menu | <img src="docs/screenshots/desktop_view/restaurent_menu.png" alt="Restaurant menu" width="480"> |
| Account sign-in | <img src="docs/screenshots/desktop_view/login_page.png" alt="Account sign-in page" width="480"> |
| Profile preferences | <img src="docs/screenshots/desktop_view/prefernce_page.png" alt="Profile preferences" width="480"> |
| Genie restaurant discovery conversation | <img src="docs/screenshots/desktop_view/genie_search.png" alt="Genie restaurant discovery conversation" width="480"> |
| Genie ordering conversation | <img src="docs/screenshots/desktop_view/genie_order.png" alt="Genie ordering conversation" width="480"> |
| Restaurant discovery home | <img src="docs/screenshots/desktop_view/home_page.png" alt="Restaurant discovery home page" width="480"> |
| Restaurant discovery home in dark mode | <img src="docs/screenshots/desktop_view/home_page_dark_mode.png" alt="Restaurant discovery home page in dark mode" width="480"> |

### Mobile Experience

| Feature | Preview |
| --- | --- |
| Genie conversation | <img src="docs/screenshots/mobile_view/genie_m2.jpeg" alt="Mobile Genie conversation" width="240"> |
| Order list | <img src="docs/screenshots/mobile_view/orders_m.jpeg" alt="Mobile order list" width="240"> |
| Cart | <img src="docs/screenshots/mobile_view/cart_m.jpeg" alt="Mobile cart" width="240"> |
| Genie conversation | <img src="docs/screenshots/mobile_view/genie_m1.jpeg" alt="Mobile Genie conversation" width="240"> |
| Restaurant discovery home | <img src="docs/screenshots/mobile_view/home_m.jpeg" alt="Mobile restaurant discovery home" width="240"> |

See [ARCHITECTURE.md](ARCHITECTURE.md) for request flows, system boundaries, and the Mermaid architecture diagram.
