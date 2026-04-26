from backend.repos.files import FilesBackend
from backend.repos import Donor, User
from backend import identity


def test_admin_phones_env_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PHONES", "62800,62900")
    b = FilesBackend(tmp_path)
    assert identity.is_admin(b, "62800") is True
    assert identity.is_admin(b, "62900") is True
    assert identity.is_admin(b, "62700") is False


def test_admin_via_users_table(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_PHONES", raising=False)
    b = FilesBackend(tmp_path)
    b.users.upsert(User(phone="62800", role="admin", name="Kira"))
    b.users.upsert(User(phone="62900", role="volunteer", name="Vol"))
    assert identity.is_admin(b, "62800") is True
    assert identity.is_admin(b, "62900") is False


def test_resolve_falls_back_to_donor(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_PHONES", raising=False)
    b = FilesBackend(tmp_path)
    b.donors.upsert(Donor(phone="62800", donor_code="DNR-1", name="Budi"))
    user = identity.resolve(b, "62800")
    assert user.phone == "62800"
    assert user.role == "donor"
    assert user.name == "Budi"


def test_resolve_unknown_phone_returns_unknown_donor(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_PHONES", raising=False)
    b = FilesBackend(tmp_path)
    user = identity.resolve(b, "62000")
    assert user.role == "donor"
    assert user.name == "(unknown)"
