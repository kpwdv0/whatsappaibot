import os
import requests
from dotenv import load_dotenv

load_dotenv()

GATEWAY_URL = os.environ.get("WA_GATEWAY_URL", "http://localhost:3000")


def send_text(to: str, body: str) -> dict:
    resp = requests.post(
        f"{GATEWAY_URL}/send",
        json={"to": to, "text": body},
        timeout=15,
    )
    print("gateway response:", resp.status_code, resp.text)
    return resp.json()


def send_template_intro(to: str) -> dict:
    """linked-device mode has no template restriction — send a plain opener."""
    opener = (
        "Hi! We'd like to confirm a few details about your recent donation order. "
        "Is now a good time?"
    )
    return send_text(to, opener)


def parse_inbound(payload: dict) -> tuple[str, str] | None:
    """
    The gateway posts { from, text } directly — much simpler than the Meta
    webhook envelope.  This function keeps the same signature so the router
    can call either service transparently.
    """
    try:
        return payload["from"], payload["text"]
    except KeyError:
        return None
