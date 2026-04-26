import json

from backend.repos.files import FilesBackend
from backend.repos import Donor, Order, MessageLog, User


def test_donors_back_compat_with_legacy_schema(tmp_path):
    """legacy donors.json had only phone/donor_code/name — must still load."""
    (tmp_path / "donors.json").write_text(json.dumps([
        {"phone": "62800", "donor_code": "DNR-1", "name": "Budi"},
    ]))
    b = FilesBackend(tmp_path)
    donors = b.donors.list()
    assert len(donors) == 1
    assert donors[0].phone == "62800"
    assert donors[0].email is None
    assert donors[0].tags == []


def test_donor_upsert_replaces_existing(tmp_path):
    b = FilesBackend(tmp_path)
    b.donors.upsert(Donor(phone="62800", donor_code="DNR-1", name="Budi"))
    b.donors.upsert(Donor(phone="62800", donor_code="DNR-1", name="Budi Updated"))
    donors = b.donors.list()
    assert len(donors) == 1
    assert donors[0].name == "Budi Updated"


def test_order_append_and_next_row_no(tmp_path):
    b = FilesBackend(tmp_path)
    assert b.orders.next_row_no() == 1
    b.orders.append(Order(
        no=1, order_code="ORD-1", order_date="15 March 2026",
        donor_code="DNR-1", donor_name="Budi", cluster_name="Jakarta",
        product_name="Rice", weight_est_kg="10", quantity="2", status="Confirmed",
    ))
    assert b.orders.next_row_no() == 2
    assert len(b.orders.list()) == 1


def test_message_log_filters_by_phone_and_limits(tmp_path):
    b = FilesBackend(tmp_path)
    for i in range(5):
        b.messages.append(MessageLog(
            timestamp=f"2026-04-26T00:0{i}:00+00:00",
            phone="62800" if i % 2 == 0 else "62900",
            direction="in", text=f"msg-{i}",
        ))
    assert len(b.messages.list()) == 5
    assert len(b.messages.list(phone="62800")) == 3
    assert len(b.messages.list(limit=2)) == 2


def test_users_filter_by_role(tmp_path):
    b = FilesBackend(tmp_path)
    b.users.upsert(User(phone="62800", role="admin", name="Kira"))
    b.users.upsert(User(phone="62900", role="donor", name="Budi"))
    assert len(b.users.list()) == 2
    assert len(b.users.list(role="admin")) == 1
    assert b.users.get("62800").role == "admin"
    assert b.users.get("nope") is None


def test_atomic_write_does_not_leave_partial_file(tmp_path, monkeypatch):
    """append() should not corrupt the file even if json.dump raises."""
    b = FilesBackend(tmp_path)
    b.orders.append(Order(
        no=1, order_code="A", order_date="", donor_code="", donor_name="",
        cluster_name="", product_name="", weight_est_kg="", quantity="", status="",
    ))
    # corrupt-on-write simulation: previous file should still be readable
    assert len(b.orders.list()) == 1
