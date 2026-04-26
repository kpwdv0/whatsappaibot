# whatsappaibot

WhatsApp donor-outreach bot. The agent opens a chat, walks each donor through 7 fields,
extracts answers, and writes the completed order to a pluggable backend (json files
locally, Google Sheets in prod, Zoho or anything else later).

## stack

- **gateway/** — Node + Baileys, runs WhatsApp Web in a sidecar; posts inbound messages
  to the Python backend over HTTP
- **backend/** — FastAPI app: webhook handler, agent orchestration, admin API, analytics
- **agent/kimi.py** — thin client to Moonshot's Kimi model for both reply generation
  and field extraction
- **state/conversation.py** — per-donor session state (in-memory or SQLite)
- **backend/repos/** — pluggable storage layer (`files`, `sheets`; Zoho TBD)

## quick start

```bash
cp .env.example .env   # fill in MOONSHOT_API_KEY, ADMIN_API_TOKEN at minimum
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# python backend
uvicorn backend.main:app --reload

# whatsapp gateway (separate terminal)
cd gateway && npm install && node index.js
# then open http://localhost:3000/qr and scan
```

## storage backends

Set `BACKEND_PROVIDER` in `.env`:

- `files` (default) — JSON files in `DATA_DIR`. Good for local dev.
- `sheets` — Google Sheets. Set `GOOGLE_SHEETS_ID` and either
  `GOOGLE_SERVICE_ACCOUNT_JSON` or `GOOGLE_SERVICE_ACCOUNT_FILE`. Worksheets
  (`donors`, `orders`, `message_log`, `users`) are created on first request.

To add a new provider, drop a `Backend` subclass in `backend/repos/` and wire it
into `factory.py`.

## admin api

All `/admin/*` endpoints require `X-Admin-Token: <ADMIN_API_TOKEN>`.

| Endpoint | Purpose |
|---|---|
| `GET /admin/donors` · `POST /admin/donors` | List / upsert donors |
| `GET /admin/orders` | All collected orders |
| `GET /admin/messages?phone=&limit=` | Conversation log |
| `GET /admin/users` · `POST /admin/users` | Manage admins / volunteers |
| `DELETE /admin/session/{phone}` | Force-reset a stuck conversation |
| `POST /broadcast` | Rate-limited fanout (returns a job id) |
| `GET /admin/broadcast/{job_id}` | Broadcast progress |
| `GET /admin/analytics` | Aggregate metrics |
| `GET /admin/analytics/funnel` | Per-donor funnel |
| `GET /admin/health` | Backend + session counts |

Bootstrap the first admin via `ADMIN_PHONES=628...` in env.

## tests

```bash
pip install pytest httpx
pytest tests/ -v
```

CI runs the same on every push (`.github/workflows/test.yml`).
