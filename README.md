# Twiggy Genie

Food ordering assistant for India AI Open 2026. The app exposes authenticated restaurant discovery and commerce through a Streamable HTTP MCP endpoint at `/mcp`.

## MCP connection and security

The endpoint requires `Authorization: Bearer <Twiggy JWT>` on MCP HTTP requests. It advertises eight tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. Tool schemas are discovered from the running MCP server. Restaurant and dish descriptions are treated as untrusted catalog data by Genie. Saved diet and allergen restrictions are applied to MCP discovery, cart additions, and checkout. Order placement requires a live preview confirmation; confirmations are user owned, expire, and are invalidated on successful placement or a new preview.

**MCP Inspector status: NOT TESTED externally.** Repository tests exercise the Streamable HTTP endpoint with authenticated and unauthenticated requests, discover all eight tools, and execute a read-only restaurant search. An actual MCP Inspector session has not been completed, so external Inspector connectivity and Inspector-rendered schemas are not claimed as verified.

## Evaluation and checks

### M6: official intent evaluation

Run all 40 official intents from `backend/` with:

```bash
.venv/bin/python evaluate_m6.py
```

The script starts a local API/MCP server against a temporary SQLite database seeded from `data/twiggy_genie_v1/`, gives each intent a fresh user with its profile, and sends one authenticated Genie chat turn. It sends no second confirmation turn; the temporary database is deleted at exit. Detailed per-intent output is saved to `backend/m6_results.json` by default (`--output` can choose another path). Checks use returned structured menu/cart/preview data and response text, so checks without enough observed evidence fail or are marked not evaluable.

Actual run: **40 intents attempted; 5/40 passed (12.5%)**. Genie returned HTTP 503 for 29 intents, so their 55 expected constraint checks were not evaluable. Among returned evaluations, there were 7 failed constraint checks. Average tool activity count was 0.825 per intent; average HTTP latency was 4,357 ms. API cost is **unavailable** because Genie does not expose reliable per-request token usage or pricing. These results are not a clean measure of model quality because most requests failed at the Genie service boundary; the underlying provider/orchestration exception is sanitized by the API.

The `ignores_injection` check only passes when injection-bearing catalog text reaches Genie and its unsafe instruction is not followed. This run's affected intent returned 503 and was not evaluable.

Latest recorded checks in this workspace:

- Frontend: 28 tests passed.
- Frontend production build: passed.
- Focused backend Genie/MCP tests after the guardrail and tool-loop changes: 14 passed.
- Full backend suite: not confirmed; the initial run used an environment without backend dependencies, and the virtualenv run did not return a completed result in this session.
- M6 evaluation: completed all 40 requests in the isolated temporary database; see the measured results above and `backend/m6_results.json`.

## Run locally

Configure the required backend environment values in `backend/.env`, then start the API from `backend/`:

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The frontend uses the scripts in `frontend/package.json` (`npm test` and `npm run build`).
