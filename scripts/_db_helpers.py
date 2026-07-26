"""Shared helpers for smoke tests — never touch production instance/ezn.db."""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path


def make_temp_database() -> Path:
    """Fresh temp .db path outside instance/."""
    path = Path(tempfile.gettempdir()) / f"ezn_smoke_{uuid.uuid4().hex}.db"
    path.unlink(missing_ok=True)
    return path
