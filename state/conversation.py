import json
import os
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

#these are the 7 fields we need to ask about — donor_code and donor_name come from our list
FIELD_ORDER = [
    "order_code",
    "order_date",
    "cluster_name",
    "product_name",
    "weight_est_kg",
    "quantity",
    "status",
]

#nicer labels for the ai prompt so it knows what it's asking
FIELD_LABELS = {
    "order_code": "Order Code",
    "order_date": "Order Date (must include day, month, and year, e.g. 15 March 2026)",
    "cluster_name": "Cluster Name",
    "product_name": "Product Name",
    "weight_est_kg": "Weight Estimate (kg)",
    "quantity": "Quantity",
    "status": "Status (Confirmed / Pending / Cancelled)",
}


@dataclass
class ConversationState:
    phone: str
    donor_code: str
    donor_name: str
    row_no: int
    collected: dict = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)  #[{role, content}, ...]
    step: int = 0
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed: bool = False


class _Store:
    """interface every conversation store implements."""
    def get(self, phone: str) -> ConversationState | None: raise NotImplementedError
    def create(self, phone: str, donor: dict, row_no: int) -> ConversationState: raise NotImplementedError
    def update(self, state: ConversationState) -> None: raise NotImplementedError
    def delete(self, phone: str) -> None: raise NotImplementedError
    def all_active(self) -> list[dict]: raise NotImplementedError


class MemoryConversationStore(_Store):
    """in-process; loses everything on restart. fine for dev."""
    def __init__(self):
        self._store: dict[str, ConversationState] = {}
        self._lock = threading.Lock()

    def get(self, phone: str) -> ConversationState | None:
        return self._store.get(phone)

    def create(self, phone: str, donor: dict, row_no: int) -> ConversationState:
        state = ConversationState(
            phone=phone,
            donor_code=donor["donor_code"],
            donor_name=donor["name"],
            row_no=row_no,
        )
        with self._lock:
            self._store[phone] = state
        return state

    def update(self, state: ConversationState) -> None:
        with self._lock:
            self._store[state.phone] = state

    def delete(self, phone: str) -> None:
        with self._lock:
            self._store.pop(phone, None)

    def all_active(self) -> list[dict]:
        return [self._serialize(s) for s in self._store.values()]

    @staticmethod
    def _serialize(s: ConversationState) -> dict:
        return {
            "phone": s.phone,
            "donor_name": s.donor_name,
            "donor_code": s.donor_code,
            "step": s.step,
            "collected": s.collected,
            "started_at": s.started_at,
        }


class SqliteConversationStore(_Store):
    """write-through to a sqlite file so a restart doesn't drop active chats.
    one row per phone; collected/history live as json blobs because we never
    query inside them — we just round-trip the whole state per turn."""

    _DDL = """
    CREATE TABLE IF NOT EXISTS conversations (
        phone TEXT PRIMARY KEY,
        donor_code TEXT NOT NULL,
        donor_name TEXT NOT NULL,
        row_no INTEGER NOT NULL,
        collected TEXT NOT NULL,
        history TEXT NOT NULL,
        step INTEGER NOT NULL,
        started_at TEXT NOT NULL,
        completed INTEGER NOT NULL DEFAULT 0
    );
    """

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as c:
            c.execute(self._DDL)

    def _connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode = WAL")
        c.execute("PRAGMA synchronous = NORMAL")
        return c

    @staticmethod
    def _row_to_state(row) -> ConversationState:
        return ConversationState(
            phone=row["phone"],
            donor_code=row["donor_code"],
            donor_name=row["donor_name"],
            row_no=row["row_no"],
            collected=json.loads(row["collected"]),
            history=json.loads(row["history"]),
            step=row["step"],
            started_at=row["started_at"],
            completed=bool(row["completed"]),
        )

    def get(self, phone: str) -> ConversationState | None:
        with self._connect() as c:
            row = c.execute(
                "SELECT * FROM conversations WHERE phone = ?", (phone,)
            ).fetchone()
        return self._row_to_state(row) if row else None

    def create(self, phone: str, donor: dict, row_no: int) -> ConversationState:
        state = ConversationState(
            phone=phone,
            donor_code=donor["donor_code"],
            donor_name=donor["name"],
            row_no=row_no,
        )
        self._upsert(state)
        return state

    def update(self, state: ConversationState) -> None:
        self._upsert(state)

    def _upsert(self, state: ConversationState) -> None:
        with self._lock, self._connect() as c:
            c.execute(
                """INSERT INTO conversations
                   (phone, donor_code, donor_name, row_no, collected, history, step, started_at, completed)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(phone) DO UPDATE SET
                     donor_code=excluded.donor_code,
                     donor_name=excluded.donor_name,
                     row_no=excluded.row_no,
                     collected=excluded.collected,
                     history=excluded.history,
                     step=excluded.step,
                     started_at=excluded.started_at,
                     completed=excluded.completed""",
                (
                    state.phone, state.donor_code, state.donor_name, state.row_no,
                    json.dumps(state.collected, ensure_ascii=False),
                    json.dumps(state.history, ensure_ascii=False),
                    state.step, state.started_at, int(state.completed),
                ),
            )

    def delete(self, phone: str) -> None:
        with self._lock, self._connect() as c:
            c.execute("DELETE FROM conversations WHERE phone = ?", (phone,))

    def all_active(self) -> list[dict]:
        with self._connect() as c:
            rows = c.execute(
                "SELECT phone, donor_name, donor_code, step, collected, started_at "
                "FROM conversations WHERE completed = 0"
            ).fetchall()
        return [
            {
                "phone": r["phone"],
                "donor_name": r["donor_name"],
                "donor_code": r["donor_code"],
                "step": r["step"],
                "collected": json.loads(r["collected"]),
                "started_at": r["started_at"],
            }
            for r in rows
        ]


def _make_store() -> _Store:
    kind = (os.environ.get("CONVERSATION_STORE") or "memory").lower()
    if kind == "sqlite":
        path = os.environ.get("CONVERSATION_DB_PATH", "./data/conversations.sqlite")
        return SqliteConversationStore(path)
    return MemoryConversationStore()


#singleton — shared across all requests in the process
store: _Store = _make_store()


def get_current_field(state: ConversationState) -> str | None:
    """returns the field label we're currently asking for, or None if done"""
    if state.step >= len(FIELD_ORDER):
        return None
    return FIELD_LABELS[FIELD_ORDER[state.step]]


def get_current_field_key(state: ConversationState) -> str | None:
    """returns the raw dict key for the current field"""
    if state.step >= len(FIELD_ORDER):
        return None
    return FIELD_ORDER[state.step]


def mark_field(state: ConversationState, value: str) -> bool:
    """store the value for current field, advance step. returns True if all done"""
    key = FIELD_ORDER[state.step]
    state.collected[key] = value.strip()
    state.step += 1
    state.completed = state.step >= len(FIELD_ORDER)
    return state.completed
