import os
import time

import requests
from dotenv import load_dotenv

load_dotenv()

GATEWAY_URL = os.environ.get("WA_GATEWAY_URL", "http://localhost:3000")
_TIMEOUT = float(os.environ.get("WA_GATEWAY_TIMEOUT", "15"))
_MAX_RETRIES = int(os.environ.get("WA_GATEWAY_RETRIES", "3"))


def _post_with_retry(path: str, payload: dict) -> dict:
    """retry on transient errors with exponential backoff. raises on final failure
    so the caller can log it to message_log as a failed send."""
    last_err: Exception | None = None
    for attempt in range(_MAX_RETRIES):
        try:
            resp = requests.post(
                f"{GATEWAY_URL}{path}",
                json=payload,
                timeout=_TIMEOUT,
            )
            if resp.status_code < 500 and resp.status_code != 429:
                # 4xx (other than rate limit) is a permanent fail — don't retry
                resp.raise_for_status()
                return resp.json()
            last_err = requests.HTTPError(f"{resp.status_code}: {resp.text}")
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_err = exc
        # 0.5s, 1s, 2s
        time.sleep(0.5 * (2 ** attempt))
    raise RuntimeError(f"gateway send failed after {_MAX_RETRIES} attempts: {last_err}")


def send_text(to: str, body: str) -> dict:
    return _post_with_retry("/send", {"to": to, "text": body})


def send_template_intro(to: str) -> dict:
    """linked-device mode has no template restriction — send a plain opener."""
    opener = (
        "Hi! We'd like to confirm a few details about your recent donation order. "
        "Is now a good time?"
    )
    return send_text(to, opener)


def parse_inbound(payload: dict) -> tuple[str, str] | None:
    """The gateway posts { from, text } directly."""
    try:
        return payload["from"], payload["text"]
    except KeyError:
        return None
