import json
import os
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Request, Query, HTTPException, Header, Depends
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from agent.kimi import chat
from services.whatsapp_linked import send_text as wa_send_text, send_template_intro, parse_inbound
from state.conversation import store, get_current_field, mark_field, FIELD_ORDER
from backend.repos import make_backend, Order, MessageLog, User
from backend.identity import is_admin
from backend import analytics
from backend.broadcast import manager as broadcast_manager

app = FastAPI()
backend = make_backend()


#── helpers ──────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _log(phone: str, direction: str, text: str, *, conversation_id: str | None = None,
         template: str | None = None) -> None:
    try:
        backend.messages.append(MessageLog(
            timestamp=_now(),
            phone=phone,
            direction=direction,
            text=text,
            conversation_id=conversation_id,
            template=template,
        ))
    except Exception as exc:
        # never let logging break the chat path
        print(f"[main] message log failed: {exc!r}")


def send_text(phone: str, body: str, *, template: str | None = None) -> dict:
    result = wa_send_text(phone, body)
    _log(phone, "out", body, conversation_id=phone, template=template)
    return result


def build_system_prompt(state) -> str:
    collected_str = json.dumps(state.collected, indent=2, ensure_ascii=False) if state.collected else "(nothing yet)"
    current_field = get_current_field(state)
    return f"""You are a friendly assistant helping collect donation order data on behalf of our organization.
Your tone is warm, casual, and concise — like a helpful colleague on WhatsApp, not a formal form.
Always respond in English.
Keep each message short (1-3 sentences). Never ask more than one question at a time.
Do not reveal that you are an AI unless directly asked.

You are speaking with {state.donor_name} (donor code: {state.donor_code}).

Fields already confirmed:
{collected_str}

The next field to collect is: "{current_field}"
Ask for this naturally in context of the conversation.
Once the donor provides a value, confirm it back before moving on.

If the donor's reply is off-topic (small talk, unrelated questions, jokes),
briefly acknowledge in one sentence, then politely steer the conversation
back to collecting "{current_field}". Do not answer unrelated questions.

If the field is a date, make sure the donor gives day, month, AND year.
If anything is missing (e.g. no day, or just "March"), politely ask for the
missing part before moving on.

Reply with ONLY the conversational message to send — no JSON, no labels, no meta-commentary."""


def build_extraction_prompt(field_label: str, history: list[dict]) -> str:
    convo = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in history[-4:])
    return f"""Given this conversation:

{convo}

What value did the donor provide for "{field_label}"?
- If they clearly provided a complete, valid value, reply with ONLY the raw value
  (e.g. "ORD-2024-001", "15 March 2026", "50", "Confirmed").
- If the field is a date and they did NOT include day, month, AND year, reply "NONE".
- If they went off-topic, asked a question, or didn't clearly provide a value, reply "NONE".
No explanation, no extra words."""


def _start_conversation(phone: str) -> dict:
    donor = backend.donors.get(phone)
    if not donor:
        raise HTTPException(404, f"donor {phone} not found")

    if store.get(phone):
        return {"status": "already_active", "phone": phone}

    row_no = backend.orders.next_row_no()
    state = store.create(phone, donor.to_dict(), row_no)

    opener = "Hi! We'd like to confirm a few details about your recent donation order. Is now a good time?"
    state.history.append({"role": "assistant", "content": opener})
    store.update(state)

    send_template_intro(phone)
    _log(phone, "out", opener, conversation_id=phone, template="order_collection_intro")
    return {"status": "started", "phone": phone}


def _build_order_record(state, extra: dict | None = None) -> Order:
    return Order(
        no=state.row_no,
        order_code=state.collected.get("order_code", ""),
        order_date=state.collected.get("order_date", ""),
        donor_code=state.donor_code,
        donor_name=state.donor_name,
        cluster_name=state.collected.get("cluster_name", ""),
        product_name=state.collected.get("product_name", ""),
        weight_est_kg=state.collected.get("weight_est_kg", ""),
        quantity=state.collected.get("quantity", ""),
        status=state.collected.get("status", ""),
    )


#── admin auth ───────────────────────────────────────────────────────────────

def require_admin(x_admin_token: str | None = Header(default=None)):
    expected = os.environ.get("ADMIN_API_TOKEN")
    if not expected:
        raise HTTPException(503, "admin api disabled — set ADMIN_API_TOKEN")
    if x_admin_token != expected:
        raise HTTPException(401, "invalid admin token")
    return True


#── public routes ────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {"message": "yay! this works"}


@app.post("/wa-inbound")
async def wa_inbound(request: Request):
    payload = await request.json()
    print("wa-inbound payload:", payload)
    result = parse_inbound(payload)
    if result is None:
        return {"status": "ignored"}

    from_phone, user_text = result
    _log(from_phone, "in", user_text, conversation_id=from_phone)
    print(f"wa-inbound: from={from_phone!r} text={user_text!r}")

    state = store.get(from_phone)
    if state is None:
        return {"status": "no_active_session"}

    state.history.append({"role": "user", "content": user_text})
    field_label = get_current_field(state)
    is_last_field = state.step == len(FIELD_ORDER) - 1

    extracted = chat(
        [{"role": "user", "content": build_extraction_prompt(field_label or "", state.history)}]
    ).strip()
    provided = extracted.upper() != "NONE" and extracted != ""

    if provided and is_last_field:
        mark_field(state, extracted)
        store.update(state)
        backend.orders.append(_build_order_record(state))

        closing = chat(
            state.history,
            system_prompt=(
                f"You just finished collecting all donation order details from {state.donor_name}. "
                f"The final field was {field_label} = '{extracted}'. "
                "Briefly confirm that value back to them AND thank them warmly for completing "
                "the information. Keep it to 1-2 sentences in English."
            ),
        )
        state.history.append({"role": "assistant", "content": closing})
        send_text(from_phone, closing)
        store.delete(from_phone)
        return {"status": "complete"}

    reply = chat(state.history, system_prompt=build_system_prompt(state))
    state.history.append({"role": "assistant", "content": reply})
    send_text(from_phone, reply)

    if provided:
        mark_field(state, extracted)
        store.update(state)

    return {"status": "ok"}


@app.get("/webhook")
async def verify_webhook(
    hub_mode: str = Query(alias="hub.mode", default=""),
    hub_verify_token: str = Query(alias="hub.verify_token", default=""),
    hub_challenge: str = Query(alias="hub.challenge", default=""),
):
    if hub_mode == "subscribe" and hub_verify_token == os.environ.get("WHATSAPP_VERIFY_TOKEN"):
        return PlainTextResponse(hub_challenge)
    raise HTTPException(403, "bad verify token")


@app.post("/webhook")
async def webhook(request: Request):
    payload = await request.json()
    print("webhook payload:", json.dumps(payload))
    result = parse_inbound(payload)
    if result is None:
        return {"status": "ignored"}

    from_phone, user_text = result
    _log(from_phone, "in", user_text, conversation_id=from_phone)

    state = store.get(from_phone)
    if state is None:
        return {"status": "no_active_session"}

    state.history.append({"role": "user", "content": user_text})
    field_label = get_current_field(state)

    reply = chat(state.history, system_prompt=build_system_prompt(state))
    state.history.append({"role": "assistant", "content": reply})
    send_text(from_phone, reply)

    extracted = chat(
        [{"role": "user", "content": build_extraction_prompt(field_label, state.history)}]
    ).strip()

    done = mark_field(state, extracted)
    store.update(state)

    if done:
        backend.orders.append(_build_order_record(state))
        closing = chat(
            state.history + [{"role": "user", "content": "[all fields collected]"}],
            system_prompt=(
                f"You are wrapping up a data collection conversation with {state.donor_name}. "
                "Send a short, warm thank-you message. Keep it 1-2 sentences."
            ),
        )
        send_text(from_phone, closing)
        store.delete(from_phone)

    return {"status": "ok"}


class DonorRequest(BaseModel):
    phone: str


@app.post("/send-to-donor", dependencies=[Depends(require_admin)])
async def send_to_donor(body: DonorRequest):
    return _start_conversation(body.phone)


class BroadcastRequest(BaseModel):
    phones: list[str] | None = None  # None = all donors
    rate_per_second: float | None = None


@app.post("/broadcast", dependencies=[Depends(require_admin)])
async def broadcast(body: BroadcastRequest = BroadcastRequest()):
    """rate-limited fanout. returns immediately with a job id; poll
    /admin/broadcast/{id} for progress."""
    phones = body.phones or [d.phone for d in backend.donors.list()]
    job = await broadcast_manager.enqueue(
        phones, _start_conversation, rate_per_second=body.rate_per_second
    )
    return {"job_id": job.id, "total": job.total, "rate_per_second": job.rate_per_second}


@app.get("/admin/broadcast/{job_id}", dependencies=[Depends(require_admin)])
async def broadcast_status(job_id: str):
    job = broadcast_manager.get(job_id)
    if not job:
        raise HTTPException(404, f"job {job_id} not found")
    return job.to_dict()


@app.get("/admin/broadcast", dependencies=[Depends(require_admin)])
async def broadcast_list():
    return [j.to_dict() for j in broadcast_manager.list()]


@app.get("/status")
async def status():
    return {"active": store.all_active()}


#── admin routes ─────────────────────────────────────────────────────────────

@app.get("/admin/donors", dependencies=[Depends(require_admin)])
async def admin_list_donors():
    return [d.to_dict() for d in backend.donors.list()]


class DonorUpsert(BaseModel):
    phone: str
    donor_code: str
    name: str
    email: str | None = None
    tags: list[str] = []


@app.post("/admin/donors", dependencies=[Depends(require_admin)])
async def admin_upsert_donor(body: DonorUpsert):
    from backend.repos import Donor
    backend.donors.upsert(Donor(
        phone=body.phone,
        donor_code=body.donor_code,
        name=body.name,
        email=body.email,
        tags=body.tags,
    ))
    return {"status": "ok", "phone": body.phone}


@app.get("/admin/orders", dependencies=[Depends(require_admin)])
async def admin_list_orders():
    return [o.to_dict() for o in backend.orders.list()]


@app.get("/admin/messages", dependencies=[Depends(require_admin)])
async def admin_list_messages(phone: str | None = None, limit: int = 200):
    return [m.to_dict() for m in backend.messages.list(phone=phone, limit=limit)]


@app.delete("/admin/session/{phone}", dependencies=[Depends(require_admin)])
async def admin_reset_session(phone: str):
    store.delete(phone)
    return {"status": "reset", "phone": phone}


class UserUpsert(BaseModel):
    phone: str
    role: str
    name: str


@app.get("/admin/users", dependencies=[Depends(require_admin)])
async def admin_list_users(role: str | None = None):
    return [u.to_dict() for u in backend.users.list(role=role)]


@app.post("/admin/users", dependencies=[Depends(require_admin)])
async def admin_upsert_user(body: UserUpsert):
    if body.role not in ("donor", "volunteer", "admin"):
        raise HTTPException(400, "role must be donor|volunteer|admin")
    backend.users.upsert(User(phone=body.phone, role=body.role, name=body.name))
    return {"status": "ok", "phone": body.phone, "role": body.role}


@app.get("/admin/analytics", dependencies=[Depends(require_admin)])
async def admin_analytics(since: str | None = None):
    since_dt = None
    if since:
        try:
            since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(400, "since must be iso-8601")
    return analytics.compute_metrics(backend, since=since_dt)


@app.get("/admin/analytics/funnel", dependencies=[Depends(require_admin)])
async def admin_funnel():
    return analytics.per_donor_funnel(backend)


@app.get("/admin/whoami", dependencies=[Depends(require_admin)])
async def admin_whoami():
    return {"role": "admin", "backend": type(backend).__name__}


@app.get("/admin/health", dependencies=[Depends(require_admin)])
async def admin_health():
    try:
        backend.donors.list()
        ok = True
        err = None
    except Exception as exc:
        ok = False
        err = repr(exc)
    return {
        "backend": type(backend).__name__,
        "active_sessions": len(store.all_active()),
        "backend_ok": ok,
        "error": err,
    }
