"""Smoke test for Feature 6 — Contacts & Search."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from _db_helpers import make_temp_database  # noqa: E402


def csrf_from(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "CSRF missing"
    return match.group(1)


def login(client, email: str = "haileab@ezn.com") -> None:
    page = client.get("/login")
    csrf = csrf_from(page.get_data(as_text=True))
    response = client.post(
        "/login",
        data={"csrf_token": csrf, "email": email, "password": "password123"},
        follow_redirects=False,
    )
    assert response.status_code == 302


def main() -> None:
    db_path = make_temp_database()

    app = create_app()
    app.config["DATABASE_PATH"] = str(db_path)
    app.config["TESTING"] = True

    with app.app_context():
        from db import init_db

        init_db()

    client = app.test_client()
    login(client)

    page = client.get("/contacts")
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert "Kaleab" in body
    assert "Natnael" in body
    # Viewer should not see themselves
    assert "@haileab" not in body or body.count("haileab") == 0

    search = client.get("/contacts?q=kaleab")
    assert search.status_code == 200
    text = search.get_data(as_text=True)
    assert "Kaleab" in text
    assert "Yohannes" not in text

    empty = client.get("/contacts?q=zzzz-no-such-user")
    assert b"No matches" in empty.data

    # Call without subscription redirects to packages/verify
    with app.app_context():
        from services import auth_service

        other = auth_service.get_user_by_email("kaleab@ezn.com")
        assert other is not None
        other_id = other["id"]

    call = client.get(f"/call/{other_id}", follow_redirects=False)
    assert call.status_code == 302

    print("ALL CONTACTS SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
