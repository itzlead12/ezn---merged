"""Print tables and seed users from the single app database."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from db import get_db  # noqa: E402


def main() -> None:
    app = create_app()
    with app.app_context():
        db = get_db()
        tables = [
            r[0]
            for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
        users = db.execute("SELECT email FROM users ORDER BY id").fetchall()
        print("path:", app.config["DATABASE_PATH"])
        print("tables:", tables)
        print("users:", [u["email"] for u in users])


if __name__ == "__main__":
    main()
