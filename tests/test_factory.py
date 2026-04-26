import pytest

from backend.repos.factory import make_backend
from backend.repos.files import FilesBackend


def test_files_is_default(monkeypatch, tmp_path):
    monkeypatch.delenv("BACKEND_PROVIDER", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    b = make_backend()
    assert isinstance(b, FilesBackend)


def test_explicit_files_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("BACKEND_PROVIDER", "files")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert isinstance(make_backend(), FilesBackend)


def test_unknown_provider_raises(monkeypatch):
    monkeypatch.setenv("BACKEND_PROVIDER", "mongodb")
    with pytest.raises(ValueError):
        make_backend()
