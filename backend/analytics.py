"""metrics computed on demand from message_log + orders.

we deliberately don't store derived metrics — every number here is
re-derivable, so backfills and bug fixes are cheap. if a number gets
expensive to compute (>1s), cache it; don't denormalize."""

from collections import defaultdict
from datetime import datetime, timezone

from backend.repos.base import Backend


def _parse_iso(s: str) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def compute_metrics(backend: Backend, since: datetime | None = None) -> dict:
    """top-level snapshot. cheap enough to call on every /analytics hit for
    a small ngo; add caching once message_log crosses ~50k rows."""
    msgs = backend.messages.list(limit=100_000)
    orders = backend.orders.list()

    if since:
        msgs = [m for m in msgs if (_parse_iso(m.timestamp) or datetime.now(timezone.utc)) >= since]

    contacted: set[str] = set()
    responded: set[str] = set()
    first_outbound: dict[str, datetime] = {}
    first_inbound_after: dict[str, datetime] = {}
    msg_counts: dict[str, int] = defaultdict(int)

    for m in msgs:
        ts = _parse_iso(m.timestamp)
        msg_counts[m.phone] += 1
        if m.direction == "out":
            contacted.add(m.phone)
            if ts and m.phone not in first_outbound:
                first_outbound[m.phone] = ts
        elif m.direction == "in":
            responded.add(m.phone)
            if ts and m.phone in first_outbound and m.phone not in first_inbound_after:
                if ts >= first_outbound[m.phone]:
                    first_inbound_after[m.phone] = ts

    # response rate = donors who replied at least once / donors we contacted
    response_rate = (
        len(responded & contacted) / len(contacted) if contacted else 0.0
    )

    # conversion = donors with a completed order / donors contacted
    converters = {o.donor_code for o in orders if o.donor_code}
    # we map donor_code -> phone via the donors sheet
    code_to_phone = {d.donor_code: d.phone for d in backend.donors.list()}
    converter_phones = {
        code_to_phone[c] for c in converters if c in code_to_phone
    }
    conversion_rate = (
        len(converter_phones & contacted) / len(contacted) if contacted else 0.0
    )

    # median time-to-first-response in seconds
    deltas = [
        (first_inbound_after[p] - first_outbound[p]).total_seconds()
        for p in first_inbound_after
    ]
    deltas.sort()
    median_ttfr = deltas[len(deltas) // 2] if deltas else None

    # rough volunteer time saved: assume 4 minutes of manual data-entry per
    # completed order (configurable). this is a coarse estimate, not a claim.
    minutes_saved = len(orders) * 4

    return {
        "donors_contacted": len(contacted),
        "donors_responded": len(responded & contacted),
        "response_rate": round(response_rate, 3),
        "orders_completed": len(orders),
        "conversion_rate": round(conversion_rate, 3),
        "median_time_to_first_response_sec": median_ttfr,
        "messages_total": len(msgs),
        "estimated_minutes_saved": minutes_saved,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }


def per_donor_funnel(backend: Backend) -> list[dict]:
    """a row per phone: contacted/responded/converted — useful for an admin ui."""
    msgs = backend.messages.list(limit=100_000)
    orders = backend.orders.list()
    code_to_phone = {d.donor_code: d.phone for d in backend.donors.list()}
    converted = {
        code_to_phone.get(o.donor_code) for o in orders if o.donor_code in code_to_phone
    }

    by_phone: dict[str, dict] = {}
    for m in msgs:
        row = by_phone.setdefault(m.phone, {
            "phone": m.phone, "outbound": 0, "inbound": 0,
            "first_seen": m.timestamp, "last_seen": m.timestamp,
        })
        if m.direction == "out":
            row["outbound"] += 1
        else:
            row["inbound"] += 1
        if m.timestamp < row["first_seen"]:
            row["first_seen"] = m.timestamp
        if m.timestamp > row["last_seen"]:
            row["last_seen"] = m.timestamp

    for phone, row in by_phone.items():
        row["responded"] = row["inbound"] > 0
        row["converted"] = phone in converted

    return list(by_phone.values())
