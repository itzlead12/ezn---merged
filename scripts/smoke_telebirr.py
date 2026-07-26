"""Smoke test for Feature 4 — Telebirr Verification."""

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


def login(client) -> None:
    page = client.get("/login")
    csrf = csrf_from(page.get_data(as_text=True))
    response = client.post(
        "/login",
        data={
            "csrf_token": csrf,
            "email": "kaleab@ezn.com",
            "password": "password123",
        },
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

    page = client.get("/verify/telebirr")
    assert page.status_code == 200
    csrf = csrf_from(page.get_data(as_text=True))

    bad = client.post(
        "/verify/telebirr",
        data={"csrf_token": csrf, "step": "start", "telebirr_phone": "0712345678"},
        follow_redirects=True,
    )
    assert b"09" in bad.data

    page = client.get("/verify/telebirr")
    csrf = csrf_from(page.get_data(as_text=True))
    start = client.post(
        "/verify/telebirr",
        data={"csrf_token": csrf, "step": "start", "telebirr_phone": "0911223344"},
        follow_redirects=False,
    )
    assert start.status_code == 302

    page = client.get("/verify/telebirr")
    csrf = csrf_from(page.get_data(as_text=True))
    wrong = client.post(
        "/verify/telebirr",
        data={"csrf_token": csrf, "step": "confirm", "otp": "111111"},
        follow_redirects=True,
    )
    assert b"Invalid OTP" in wrong.data

    page = client.get("/verify/telebirr")
    csrf = csrf_from(page.get_data(as_text=True))
    ok = client.post(
        "/verify/telebirr",
        data={"csrf_token": csrf, "step": "confirm", "otp": "123456"},
        follow_redirects=False,
    )
    assert ok.status_code == 302
    assert "/profile" in ok.headers["Location"]

    with app.app_context():
        from services import auth_service

        user = auth_service.get_user_by_email("kaleab@ezn.com")
        assert user["telebirr_verified"] == 1
        assert user["telebirr_phone"] == "0911223344"

    hub = client.get("/verify")
    assert b"Telebirr" in hub.data
    assert b"Verified" in hub.data

    print("ALL TELEBIRR SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
