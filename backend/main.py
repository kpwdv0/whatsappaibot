import hmac
import hashlib
import json
import os
from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Request, Query, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from agent.kimi import chat
from services.whatsapp_linked import send_text, send_template_intro, parse_inbound
from services.storage import load_donors, save_order, next_row_no
from state.conversation import store, get_current_field, get_current_field_key, mark_field, FIELD_ORDER

app = FastAPI()


#── helpers ──────────────────────────────────────────────────────────────────

def build_system_prompt(state) -> str:
    """
    assemble the system prompt for kimi on each turn.
    we tell it who it's talking to, what's already collected, and what to ask next.
    """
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
    """second kimi call: pull the raw value out of the conversation"""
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
    """shared logic for /send-to-donor and /broadcast"""
    donors = load_donors()
    donor = next((d for d in donors if d["phone"] == phone), None)
    if not donor:
        raise HTTPException(404, f"donor {phone} not found in donors.json")

    #skip if already mid-conversation
    if store.get(phone):
        return {"status": "already_active", "phone": phone}

    row_no = next_row_no()
    state = store.create(phone, donor, row_no)

    #send the pre-approved template to open the conversation (whatsapp requires this for cold outreach)
    opener = "Hi! We'd like to confirm a few details about your recent donation order. Is now a good time?"
    state.history.append({"role": "assistant", "content": opener})
    store.update(state)

    send_template_intro(phone)
    return {"status": "started", "phone": phone}


#── routes ───────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {"message": "yay! this works"}


@app.delete("/session/{phone}")
async def reset_donor(phone: str):
    store.delete(phone)
    return {"status": "reset", "phone": phone}


@app.post("/wa-inbound")
async def wa_inbound(request: Request):
    """receives messages forwarded by the local whatsapp-web.js gateway"""
    payload = await request.json()
    print("wa-inbound payload:", payload)
    result = parse_inbound(payload)
    if result is None:
        print("wa-inbound: ignored (parse returned None)")
        return {"status": "ignored"}

    from_phone, user_text = result
    print(f"wa-inbound: from={from_phone!r} text={user_text!r}")

    state = store.get(from_phone)
    print(f"wa-inbound: state={'found' if state else 'NONE — no active session'}")
    if state is None:
        return {"status": "no_active_session"}

    state.history.append({"role": "user", "content": user_text})

    field_label = get_current_field(state)
    is_last_field = state.step == len(FIELD_ORDER) - 1

    # first, check if the donor actually provided a usable value
    extracted = chat(
        [{"role": "user", "content": build_extraction_prompt(field_label or "", state.history)}]
    ).strip()

    provided = extracted.upper() != "NONE" and extracted != ""
    print(f"wa-inbound: field={field_label!r} extracted={extracted!r} provided={provided}")

    if provided and is_last_field:
        # last field done — skip the intermediate reply, send one combined closing
        mark_field(state, extracted)
        store.update(state)

        record = {
            "no": state.row_no,
            "order_code": state.collected.get("order_code"),
            "order_date": state.collected.get("order_date"),
            "donor_code": state.donor_code,
            "donor_name": state.donor_name,
            "cluster_name": state.collected.get("cluster_name"),
            "product_name": state.collected.get("product_name"),
            "weight_est_kg": state.collected.get("weight_est_kg"),
            "quantity": state.collected.get("quantity"),
            "status": state.collected.get("status"),
        }
        save_order(record)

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

    # normal flow: generate conversational reply (handles off-topic + missing info)
    reply = chat(state.history, system_prompt=build_system_prompt(state))
    state.history.append({"role": "assistant", "content": reply})
    send_text(from_phone, reply)

    # only advance the step if the donor actually provided a valid value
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
    """meta pings this to confirm our webhook is real before activating it"""
    if hub_mode == "subscribe" and hub_verify_token == os.environ.get("WHATSAPP_VERIFY_TOKEN"):
        return PlainTextResponse(hub_challenge)
    raise HTTPException(403, "bad verify token")


@app.post("/webhook")
async def webhook(request: Request):
    """all inbound whatsapp events land here"""
    raw_body = await request.body()

    #meta signs with the App Secret — skip strict checking for now, just log
    sig_header = request.headers.get("X-Hub-Signature-256", "")

    payload = await request.json()
    print("webhook payload:", json.dumps(payload))

    #parse out (phone, text) — returns None for non-text events like receipts
    result = parse_inbound(payload)
    if result is None:
        return {"status": "ignored"}  #must return 200 or meta will retry

    from_phone, user_text = result

    #only respond if we started this conversation
    state = store.get(from_phone)
    if state is None:
        return {"status": "no_active_session"}

    #add their message to history
    state.history.append({"role": "user", "content": user_text})

    field_key = get_current_field_key(state)
    field_label = get_current_field(state)

    #call 1: generate the conversational reply and send it
    reply = chat(state.history, system_prompt=build_system_prompt(state))
    state.history.append({"role": "assistant", "content": reply})
    send_text(from_phone, reply)

    #call 2: extract the actual value from the exchange
    extracted = chat(
        [{"role": "user", "content": build_extraction_prompt(field_label, state.history)}]
    ).strip()

    #store the value and advance the step
    done = mark_field(state, extracted)
    store.update(state)

    if done:
        #all fields collected — save the record
        record = {
            "no": state.row_no,
            "order_code": state.collected.get("order_code"),
            "order_date": state.collected.get("order_date"),
            "donor_code": state.donor_code,
            "donor_name": state.donor_name,
            "cluster_name": state.collected.get("cluster_name"),
            "product_name": state.collected.get("product_name"),
            "weight_est_kg": state.collected.get("weight_est_kg"),
            "quantity": state.collected.get("quantity"),
            "status": state.collected.get("status"),
        }
        save_order(record)

        #send a friendly closing message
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


@app.post("/send-to-donor")
async def send_to_donor(body: DonorRequest):
    """kick off a conversation with a single donor by their phone number"""
    return _start_conversation(body.phone)


@app.post("/broadcast")
async def broadcast():
    """message all donors in donors.json — skips anyone already mid-conversation"""
    donors = load_donors()
    sent = []
    skipped = []

    for donor in donors:
        phone = donor["phone"]
        result = _start_conversation(phone)
        if result["status"] == "started":
            sent.append(phone)
        else:
            skipped.append(phone)

    return {"sent": sent, "skipped": skipped}


@app.get("/status")
async def status():
    """debug: see all in-progress conversations"""
    return {"active": store.all_active()}
