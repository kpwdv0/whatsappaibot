"""selects a Backend implementation from env. add a new provider here when
you're ready (e.g. zoho)."""

import os

from backend.repos.base import Backend


def make_backend() -> Backend:
    provider = (os.environ.get("BACKEND_PROVIDER") or "files").lower()

    if provider == "files":
        from backend.repos.files import FilesBackend
        return FilesBackend(data_dir=os.environ.get("DATA_DIR", "./data"))

    if provider == "sheets":
        from backend.repos.sheets import from_env
        return from_env()

    # placeholder: when zoho lands, add `from backend.repos.zoho import ZohoBackend`
    # and dispatch on provider == "zoho"

    raise ValueError(
        f"unknown BACKEND_PROVIDER {provider!r}. supported: files, sheets"
    )
