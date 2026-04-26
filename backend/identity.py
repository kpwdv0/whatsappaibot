"""lightweight identity for a whatsapp-first system.

the canonical id for *any* user is their e164 phone number without the leading
plus (e.g. "6281234567890"). that's the only id whatsapp gives us, so making
it the primary key everywhere avoids a join we'd otherwise pay forever.

three roles for now:
  - donor:     can receive outreach, can reply to fill out their order
  - volunteer: can read message logs, no admin endpoints (future)
  - admin:     can broadcast, reset sessions, view analytics

admins are bootstrapped from ADMIN_PHONES (comma-separated) in env so the very
first admin doesn't need a row in the users sheet to get in. once they're in
they can promote others via /admin/users.

extension points:
  - add `org_id` to User and scope every repo by it
  - swap phone for a uuid if you ever sync with a non-whatsapp channel
  - add an opt-in/opt-out flag (we'll need it for compliance once we scale)"""

import os

from backend.repos.base import Backend, User


def admin_phones_from_env() -> set[str]:
    raw = os.environ.get("ADMIN_PHONES", "")
    return {p.strip() for p in raw.split(",") if p.strip()}


def is_admin(backend: Backend, phone: str) -> bool:
    if phone in admin_phones_from_env():
        return True
    user = backend.users.get(phone)
    return bool(user and user.role == "admin")


def resolve(backend: Backend, phone: str) -> User:
    """always returns *some* User — falls back to a transient donor record so
    callers never have to handle None for unknown numbers."""
    if phone in admin_phones_from_env():
        return User(phone=phone, role="admin", name="(env-bootstrap admin)")
    existing = backend.users.get(phone)
    if existing:
        return existing
    donor = backend.donors.get(phone)
    if donor:
        return User(phone=phone, role="donor", name=donor.name)
    return User(phone=phone, role="donor", name="(unknown)")
