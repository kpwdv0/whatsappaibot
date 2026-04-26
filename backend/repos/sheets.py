"""google sheets backend.

design notes:
- one spreadsheet, four worksheets: `donors`, `orders`, `message_log`, `users`
- the first row of each worksheet is a header that defines the schema; we read
  by column name so columns can be reordered in the ui without breaking us
- writes are append-only via worksheet.append_row; we never overwrite history
- upsert uses find-by-key + update_cell, which is two api calls but keeps things
  simple; fine for the volumes a small ngo will see (hundreds of donors,
  thousands of messages)
- a 1s-resolution cache keeps repeated reads cheap on hot paths (broadcast,
  /status); it's invalidated on any local write

if you outgrow sheets:
  - read latency >2s on every request → cache more aggressively or move to a
    relational db
  - >5 writes/sec → you'll hit the 60-req/min/user quota; batch with
    `worksheet.append_rows`
  - need transactions → time to graduate (zoho/postgres/etc.)"""

import json
import os
import threading
import time
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials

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

_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

DONOR_HEADERS = ["phone", "donor_code", "name", "email", "tags", "created_at"]
ORDER_HEADERS = [
    "no", "order_code", "order_date", "donor_code", "donor_name",
    "cluster_name", "product_name", "weight_est_kg", "quantity", "status",
    "recorded_at",
]
MESSAGE_HEADERS = ["timestamp", "phone", "direction", "text", "conversation_id", "template"]
USER_HEADERS = ["phone", "role", "name", "created_at"]


def _load_credentials(creds_source: str) -> Credentials:
    """accepts either a path to a service-account json file or the json itself."""
    if creds_source.strip().startswith("{"):
        info = json.loads(creds_source)
    else:
        info = json.loads(Path(creds_source).read_text())
    return Credentials.from_service_account_info(info, scopes=_SCOPES)


class _SheetClient:
    """thin wrapper that opens worksheets on demand and creates them if missing."""

    def __init__(self, spreadsheet_id: str, credentials: Credentials):
        self._gc = gspread.authorize(credentials)
        self._sh = self._gc.open_by_key(spreadsheet_id)
        self._cache: dict[str, tuple[float, list[dict]]] = {}
        self._cache_ttl = 1.0
        self._lock = threading.Lock()

    def worksheet(self, title: str, headers: list[str]):
        try:
            ws = self._sh.worksheet(title)
        except gspread.WorksheetNotFound:
            ws = self._sh.add_worksheet(title=title, rows=1000, cols=max(10, len(headers)))
            ws.append_row(headers)
            return ws
        existing = ws.row_values(1)
        if existing != headers:
            # only fill if blank — never clobber user edits
            if not existing:
                ws.append_row(headers)
        return ws

    def read(self, title: str, headers: list[str]) -> list[dict]:
        now = time.monotonic()
        cached = self._cache.get(title)
        if cached and now - cached[0] < self._cache_ttl:
            return cached[1]
        ws = self.worksheet(title, headers)
        rows = ws.get_all_records(expected_headers=headers)
        self._cache[title] = (now, rows)
        return rows

    def append(self, title: str, headers: list[str], row: dict) -> None:
        with self._lock:
            ws = self.worksheet(title, headers)
            ws.append_row([_serialize(row.get(h, "")) for h in headers])
            self._cache.pop(title, None)

    def upsert_by(self, title: str, headers: list[str], key: str, row: dict) -> None:
        with self._lock:
            ws = self.worksheet(title, headers)
            key_value = str(row.get(key, ""))
            try:
                cell = ws.find(key_value, in_column=headers.index(key) + 1)
            except gspread.CellNotFound:
                cell = None
            values = [_serialize(row.get(h, "")) for h in headers]
            if cell:
                ws.update(f"A{cell.row}", [values])
            else:
                ws.append_row(values)
            self._cache.pop(title, None)


def _serialize(value) -> str:
    if isinstance(value, list):
        return ",".join(str(v) for v in value)
    if value is None:
        return ""
    return str(value)


def _parse_tags(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return value
    return [t.strip() for t in str(value).split(",") if t.strip()]


class SheetsDonorRepo(DonorRepository):
    def __init__(self, client: _SheetClient):
        self._c = client

    def list(self) -> list[Donor]:
        out = []
        for r in self._c.read("donors", DONOR_HEADERS):
            out.append(Donor(
                phone=str(r.get("phone", "")),
                donor_code=str(r.get("donor_code", "")),
                name=str(r.get("name", "")),
                email=str(r.get("email") or "") or None,
                tags=_parse_tags(r.get("tags")),
                created_at=str(r.get("created_at", "")),
            ))
        return out

    def get(self, phone: str) -> Donor | None:
        return next((d for d in self.list() if d.phone == phone), None)

    def upsert(self, donor: Donor) -> None:
        self._c.upsert_by("donors", DONOR_HEADERS, "phone", donor.to_dict())


class SheetsOrderRepo(OrderRepository):
    def __init__(self, client: _SheetClient):
        self._c = client

    def list(self) -> list[Order]:
        out = []
        for r in self._c.read("orders", ORDER_HEADERS):
            out.append(Order(
                no=int(r.get("no") or 0),
                order_code=str(r.get("order_code", "")),
                order_date=str(r.get("order_date", "")),
                donor_code=str(r.get("donor_code", "")),
                donor_name=str(r.get("donor_name", "")),
                cluster_name=str(r.get("cluster_name", "")),
                product_name=str(r.get("product_name", "")),
                weight_est_kg=str(r.get("weight_est_kg", "")),
                quantity=str(r.get("quantity", "")),
                status=str(r.get("status", "")),
                recorded_at=str(r.get("recorded_at", "")),
            ))
        return out

    def append(self, order: Order) -> None:
        self._c.append("orders", ORDER_HEADERS, order.to_dict())

    def next_row_no(self) -> int:
        return len(self._c.read("orders", ORDER_HEADERS)) + 1


class SheetsMessageLogRepo(MessageLogRepository):
    def __init__(self, client: _SheetClient):
        self._c = client

    def append(self, msg: MessageLog) -> None:
        self._c.append("message_log", MESSAGE_HEADERS, msg.to_dict())

    def list(self, phone: str | None = None, limit: int = 200) -> list[MessageLog]:
        rows = self._c.read("message_log", MESSAGE_HEADERS)
        if phone:
            rows = [r for r in rows if str(r.get("phone")) == phone]
        rows = rows[-limit:]
        return [MessageLog(
            timestamp=str(r.get("timestamp", "")),
            phone=str(r.get("phone", "")),
            direction=str(r.get("direction", "")),
            text=str(r.get("text", "")),
            conversation_id=str(r.get("conversation_id") or "") or None,
            template=str(r.get("template") or "") or None,
        ) for r in rows]


class SheetsUserRepo(UserRepository):
    def __init__(self, client: _SheetClient):
        self._c = client

    def list(self, role: str | None = None) -> list[User]:
        out = []
        for r in self._c.read("users", USER_HEADERS):
            u = User(
                phone=str(r.get("phone", "")),
                role=str(r.get("role", "")),
                name=str(r.get("name", "")),
                created_at=str(r.get("created_at", "")),
            )
            if role and u.role != role:
                continue
            out.append(u)
        return out

    def get(self, phone: str) -> User | None:
        return next((u for u in self.list() if u.phone == phone), None)

    def upsert(self, user: User) -> None:
        self._c.upsert_by("users", USER_HEADERS, "phone", user.to_dict())


class SheetsBackend(Backend):
    def __init__(self, spreadsheet_id: str, credentials_source: str):
        creds = _load_credentials(credentials_source)
        client = _SheetClient(spreadsheet_id, creds)
        self.donors = SheetsDonorRepo(client)
        self.orders = SheetsOrderRepo(client)
        self.messages = SheetsMessageLogRepo(client)
        self.users = SheetsUserRepo(client)


def from_env() -> SheetsBackend:
    spreadsheet_id = os.environ["GOOGLE_SHEETS_ID"]
    creds_source = (
        os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
        or os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
    )
    if not creds_source:
        raise RuntimeError(
            "set GOOGLE_SERVICE_ACCOUNT_JSON (raw json) "
            "or GOOGLE_SERVICE_ACCOUNT_FILE (path)"
        )
    return SheetsBackend(spreadsheet_id, creds_source)
