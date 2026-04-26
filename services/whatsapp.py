import os
import requests
from dotenv import load_dotenv

load_dotenv()

GRAPH_URL = "https://graph.facebook.com/v18.0"


def send_template_intro(to: str) -> dict:
    """sends the approved intro template to kick off a conversation"""
    phone_id = os.environ["WHATSAPP_PHONE_NUMBER_ID"]
    token = os.environ["WHATSAPP_ACCESS_TOKEN"]

    url = f"{GRAPH_URL}/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "template",
        "template": {
            "name": "order_collection_intro",
            "language": {"code": "en_US"},
        },
    }

    resp = requests.post(url, headers=headers, json=payload, timeout=10)
    print("whatsapp api response:", resp.status_code, resp.text)
    return resp.json()


def send_text(to: str, body: str) -> dict:
    """send a plain text whatsapp message to a phone number (e164 without +)"""
    phone_id = os.environ["WHATSAPP_PHONE_NUMBER_ID"]
    token = os.environ["WHATSAPP_ACCESS_TOKEN"]

    url = f"{GRAPH_URL}/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": body},
    }

    resp = requests.post(url, headers=headers, json=payload, timeout=10)
    print("whatsapp api response:", resp.status_code, resp.text)
    return resp.json()


def parse_inbound(payload: dict) -> tuple[str, str] | None:
    """
    pull (from_phone, message_text) out of a meta webhook payload.
    returns None for anything that's not a plain text message — delivery receipts,
    read receipts, status updates, media, etc. we have to return 200 for all of
    those anyway so meta doesn't retry them, we just don't act on them.
    """
    try:
        entry = payload["entry"][0]
        change = entry["changes"][0]["value"]

        #status updates (delivered, read, etc.) — just ignore
        if "statuses" in change and "messages" not in change:
            return None

        messages = change.get("messages")
        if not messages:
            return None

        msg = messages[0]

        #only handle plain text for now
        if msg.get("type") != "text":
            return None

        from_phone = msg["from"]  #e164 without +, e.g. "6281234567890"
        text = msg["text"]["body"]
        return from_phone, text

    except (KeyError, IndexError):
        #malformed payload — just skip it
        return None
