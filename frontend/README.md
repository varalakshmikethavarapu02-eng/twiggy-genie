# Twiggy Genie Web App

This React + TypeScript app is a same-origin client for the existing FastAPI
backend. In development, Vite proxies `/api/*` to `http://127.0.0.1:8000`.
The browser only calls the authenticated Twiggy APIs; it never connects to MCP
or Gemini directly. The bearer token is kept in React memory and is not written
to browser storage. The current conversation ID and UI history are kept in
`sessionStorage` per signed-in email, without storing the token or checkout
confirmation capability.

## Run locally

Start the existing backend first (with its configured `.env` and uvloop):

```bash
cd ~/twiggy-genie/backend
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop uvloop
```

In another terminal:

```bash
cd ~/twiggy-genie/frontend
npm install
npm run dev
```

Open the URL printed by Vite, usually `http://localhost:5173`.

## Checkout safety

The frontend does not call `/api/orders/preview` or `/api/orders` directly.
Genie obtains and retains the backend checkout confirmation through its
conversation. The app renders the returned preview and exposes a separate
**Confirm & place order** action, which sends `I confirm` in a later chat turn.
The confirmation ID is removed from stored UI results and never displayed.
The cart sidebar uses the existing authenticated cart API for quantity edits.

## Optional capabilities and limits

- Voice input and spoken replies use browser speech APIs. Availability and
  Hindi voice quality depend on browser and installed speech voices; the UI
  reports unsupported or denied microphone access and keeps text entry usable.
- Hindi/Hinglish is guided through Genie; recognition and voice reply use the
  browser's `hi-IN` or `en-IN` locale. This was not validated across browsers.
- Weather context is requested only after the user clicks **Weather-aware idea**
  and grants geolocation. It reads current conditions from Open-Meteo without an
  API key. Denied location or unavailable weather leaves chat usable.
- The backend has no group-invite, shared-cart, or owner permission endpoints.
  Group ordering stays disabled. A secure future design is: owner creates a
  random, expiring invite; each participant authenticates and contributes via
  a user-scoped contribution cart; only the owner can combine contributions,
  preview the immutable snapshot, and confirm it in a later turn. Existing
  individual carts must remain private and unchanged.

## Checks

```bash
npm test
npm run build
```
