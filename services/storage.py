"""thin shim around the active backend.

kept so that legacy imports (`from services.storage import load_donors`) keep
working. new code should import from `backend.repos` directly."""

import csv
from datetime import datetime, timezone

from backend.repos import make_backend, Order

_backend = None


def backend():
    global _backend
    if _backend is None:
        _backend = make_backend()
    return _backend


def load_donors() -> list[dict]:
    return [d.to_dict() for d in backend().donors.list()]


def load_orders() -> list[dict]:
    return [o.to_dict() for o in backend().orders.list()]


def save_order(record: dict) -> None:
    """append one completed order. tolerates legacy dicts without recorded_at."""
    record = dict(record)
    record.setdefault("recorded_at", datetime.now(timezone.utc).isoformat())
    backend().orders.append(Order(**record))


def next_row_no() -> int:
    return backend().orders.next_row_no()


def export_csv(output_path: str) -> None:
    """dump everything from orders into a csv — handy for reports."""
    orders = load_orders()
    if not orders:
        print("no orders to export")
        return
    columns = [
        "no", "order_code", "order_date", "donor_code", "donor_name",
        "cluster_name", "product_name", "weight_est_kg", "quantity", "status",
    ]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(orders)
    print(f"exported {len(orders)} records to {output_path}")
