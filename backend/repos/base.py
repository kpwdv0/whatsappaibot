from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Donor:
    phone: str
    donor_code: str
    name: str
    email: str | None = None
    tags: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Order:
    no: int
    order_code: str
    order_date: str
    donor_code: str
    donor_name: str
    cluster_name: str
    product_name: str
    weight_est_kg: str
    quantity: str
    status: str
    recorded_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MessageLog:
    timestamp: str
    phone: str
    direction: str  # "in" or "out"
    text: str
    conversation_id: str | None = None
    template: str | None = None  # set when an outbound is a template send

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class User:
    """Anyone identified by a WhatsApp phone number — donor, volunteer, or admin."""
    phone: str
    role: str  # "donor" | "volunteer" | "admin"
    name: str
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict:
        return asdict(self)


class DonorRepository(ABC):
    @abstractmethod
    def list(self) -> list[Donor]: ...
    @abstractmethod
    def get(self, phone: str) -> Donor | None: ...
    @abstractmethod
    def upsert(self, donor: Donor) -> None: ...


class OrderRepository(ABC):
    @abstractmethod
    def list(self) -> list[Order]: ...
    @abstractmethod
    def append(self, order: Order) -> None: ...
    @abstractmethod
    def next_row_no(self) -> int: ...


class MessageLogRepository(ABC):
    @abstractmethod
    def append(self, msg: MessageLog) -> None: ...
    @abstractmethod
    def list(self, phone: str | None = None, limit: int = 200) -> list[MessageLog]: ...


class UserRepository(ABC):
    @abstractmethod
    def list(self, role: str | None = None) -> list[User]: ...
    @abstractmethod
    def get(self, phone: str) -> User | None: ...
    @abstractmethod
    def upsert(self, user: User) -> None: ...


class Backend(ABC):
    """A single provider exposes one of each repository. Adapters for Zoho or
    other providers should subclass this and supply concrete repos."""
    donors: DonorRepository
    orders: OrderRepository
    messages: MessageLogRepository
    users: UserRepository
