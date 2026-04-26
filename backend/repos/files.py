"""json-file backend — preserves the original prototype behavior.

useful as the default for local dev and as a fallback when sheets isn't configured.
each collection is a single json file; writes are full-rewrite and not safe for
concurrent processes — fine for a single-uvicorn deployment but switch to sheets
or a real DB before scaling out."""

import json
import threading
from pathlib import Path

from backend.repos.base import (
    Donor,
    Order,
    MessageLog,
    User,
    Backend,
    DonorRepository,
    OrderRepository,
    MessageLogRepository,
    UserRepository,
)

_lock = threading.Lock()


def _read_json(path: Path, default):
    if not path.exists():
        return default
    with open(path) as f:
        return json.load(f)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    tmp.replace(path)


class FilesDonorRepo(DonorRepository):
    def __init__(self, path: Path):
        self.path = path

    def list(self) -> list[Donor]:
        rows = _read_json(self.path, [])
        return [Donor(**_donor_row(r)) for r in rows]

    def get(self, phone: str) -> Donor | None:
        return next((d for d in self.list() if d.phone == phone), None)

    def upsert(self, donor: Donor) -> None:
        with _lock:
            rows = _read_json(self.path, [])
            rows = [r for r in rows if r.get("phone") != donor.phone]
            rows.append(donor.to_dict())
            _write_json(self.path, rows)


def _donor_row(row: dict) -> dict:
    """tolerate the original donors.json schema (phone, donor_code, name) by
    filling in the new optional fields."""
    return {
        "phone": row["phone"],
        "donor_code": row["donor_code"],
        "name": row["name"],
        "email": row.get("email"),
        "tags": row.get("tags", []),
        "created_at": row.get("created_at", ""),
    }


class FilesOrderRepo(OrderRepository):
    def __init__(self, path: Path):
        self.path = path

    def list(self) -> list[Order]:
        rows = _read_json(self.path, [])
        return [Order(**_order_row(r)) for r in rows]

    def append(self, order: Order) -> None:
        with _lock:
            rows = _read_json(self.path, [])
            rows.append(order.to_dict())
            _write_json(self.path, rows)

    def next_row_no(self) -> int:
        return len(_read_json(self.path, [])) + 1


def _order_row(row: dict) -> dict:
    return {
        "no": row["no"],
        "order_code": row.get("order_code", ""),
        "order_date": row.get("order_date", ""),
        "donor_code": row.get("donor_code", ""),
        "donor_name": row.get("donor_name", ""),
        "cluster_name": row.get("cluster_name", ""),
        "product_name": row.get("product_name", ""),
        "weight_est_kg": row.get("weight_est_kg", ""),
        "quantity": row.get("quantity", ""),
        "status": row.get("status", ""),
        "recorded_at": row.get("recorded_at", ""),
    }


class FilesMessageLogRepo(MessageLogRepository):
    def __init__(self, path: Path):
        self.path = path

    def append(self, msg: MessageLog) -> None:
        with _lock:
            rows = _read_json(self.path, [])
            rows.append(msg.to_dict())
            _write_json(self.path, rows)

    def list(self, phone: str | None = None, limit: int = 200) -> list[MessageLog]:
        rows = _read_json(self.path, [])
        if phone:
            rows = [r for r in rows if r.get("phone") == phone]
        rows = rows[-limit:]
        return [MessageLog(**r) for r in rows]


class FilesUserRepo(UserRepository):
    def __init__(self, path: Path):
        self.path = path

    def list(self, role: str | None = None) -> list[User]:
        rows = _read_json(self.path, [])
        users = [User(**r) for r in rows]
        if role:
            users = [u for u in users if u.role == role]
        return users

    def get(self, phone: str) -> User | None:
        return next((u for u in self.list() if u.phone == phone), None)

    def upsert(self, user: User) -> None:
        with _lock:
            rows = _read_json(self.path, [])
            rows = [r for r in rows if r.get("phone") != user.phone]
            rows.append(user.to_dict())
            _write_json(self.path, rows)


class FilesBackend(Backend):
    def __init__(self, data_dir: str | Path = "./data"):
        d = Path(data_dir)
        self.donors = FilesDonorRepo(d / "donors.json")
        self.orders = FilesOrderRepo(d / "orders.json")
        self.messages = FilesMessageLogRepo(d / "messages.json")
        self.users = FilesUserRepo(d / "users.json")
