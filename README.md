# whatsappaibot

A WhatsApp donor-outreach bot. The agent opens a chat, walks each donor through seven fields, extracts the answers, and writes the completed order to a pluggable backend (JSON files locally, Google Sheets in production, with Zoho planned).

## Stack

- `gateway/`: Node + Baileys. Runs WhatsApp Web in a sidecar process and forwards inbound messages to the Python backend over HTTP.
- `backend/`: FastAPI application. Includes the webhook handler, agent orchestration, admin API, and analytics.
- `agent/kimi.py`: Thin client to Moonshot's Kimi model, used for both reply generation and field extraction.
- `state/conversation.py`: Per-donor session state. In-memory by default, with SQLite available for restart durability.
- `backend/repos/`: Pluggable storage layer. The `files` and `sheets` providers are implemented; Zoho is on the roadmap.

## Quick start

```bash
cp .env.example .env   # set MOONSHOT_API_KEY and ADMIN_API_TOKEN at minimum
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Python backend
uvicorn backend.main:app --reload

# WhatsApp gateway (separate terminal)
cd gateway && npm install && node index.js
# Then open http://localhost:3000/qr and scan
```

## Storage backends

Set `BACKEND_PROVIDER` in `.env`:

- `files` is the default. JSON files under `DATA_DIR`, suitable for local development.
- `sheets` uses Google Sheets. Requires `GOOGLE_SHEETS_ID` plus one of `GOOGLE_SERVICE_ACCOUNT_JSON` or `GOOGLE_SERVICE_ACCOUNT_FILE`. The worksheets (`donors`, `orders`, `message_log`, `users`) are created on the first request.

To add a new provider, implement a `Backend` subclass in `backend/repos/` and register it in `factory.py`.

## Admin API

All `/admin/*` endpoints require the `X-Admin-Token: <ADMIN_API_TOKEN>` header.

| Endpoint | Description |
|---|---|
| `GET /admin/donors`, `POST /admin/donors` | List or upsert donors |
| `GET /admin/orders` | All collected orders |
| `GET /admin/messages?phone=&limit=` | Conversation log |
| `GET /admin/users`, `POST /admin/users` | Manage admins and volunteers |
| `DELETE /admin/session/{phone}` | Force-reset a stuck conversation |
| `POST /broadcast` | Rate-limited fanout, returns a job id |
| `GET /admin/broadcast/{job_id}` | Broadcast progress |
| `GET /admin/analytics` | Aggregate metrics |
| `GET /admin/analytics/funnel` | Per-donor funnel |
| `GET /admin/health` | Backend and session counts |

Set `ADMIN_PHONES=628...` to bootstrap the first admin.

## Tests

```bash
pip install pytest httpx
pytest tests/ -v
```

CI runs the same on every push (see `.github/workflows/test.yml`).
