from dataclasses import dataclass, field
from datetime import datetime, timezone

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


class ConversationStore:
    def __init__(self):
        #keyed by phone number (e.g. "6281234567890")
        self._store: dict[str, ConversationState] = {}

    def get(self, phone: str) -> ConversationState | None:
        return self._store.get(phone)

    def create(self, phone: str, donor: dict, row_no: int) -> ConversationState:
        state = ConversationState(
            phone=phone,
            donor_code=donor["donor_code"],
            donor_name=donor["name"],
            row_no=row_no,
        )
        self._store[phone] = state
        return state

    def update(self, state: ConversationState) -> None:
        #just update in place — state is mutable so this is mostly a no-op
        self._store[state.phone] = state

    def delete(self, phone: str) -> None:
        self._store.pop(phone, None)

    def all_active(self) -> list[dict]:
        #serialize for the /status endpoint
        out = []
        for s in self._store.values():
            out.append({
                "phone": s.phone,
                "donor_name": s.donor_name,
                "donor_code": s.donor_code,
                "step": s.step,
                "collected": s.collected,
                "started_at": s.started_at,
            })
        return out


#singleton — shared across all requests in the process
store = ConversationStore()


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
