"""Smoke test for Feature 5 — Subscription Packages."""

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


def login(client, email: str = "natnael@ezn.com") -> None:
    page = client.get("/login")
    csrf = csrf_from(page.get_data(as_text=True))
    response = client.post(
        "/login",
        data={"csrf_token": csrf, "email": email, "password": "password123"},
        follow_redirects=False,
    )
    assert response.status_code == 302


def verify_identity(client, app) -> None:
    # Fayda
    page = client.get("/verify/fayda")
    csrf = csrf_from(page.get_data(as_text=True))
    client.post(
        "/verify/fayda",
        data={"csrf_token": csrf, "step": "start", "fayda_id": "899988877766"},
        follow_redirects=False,
    )
    page = client.get("/verify/fayda")
    csrf = csrf_from(page.get_data(as_text=True))
    client.post(
        "/verify/fayda",
        data={"csrf_token": csrf, "step": "confirm", "otp": "123456"},
        follow_redirects=False,
    )

    # Telebirr
    page = client.get("/verify/telebirr")
    csrf = csrf_from(page.get_data(as_text=True))
    client.post(
        "/verify/telebirr",
        data={"csrf_token": csrf, "step": "start", "telebirr_phone": "0912345678"},
        follow_redirects=False,
    )
    page = client.get("/verify/telebirr")
    csrf = csrf_from(page.get_data(as_text=True))
    client.post(
        "/verify/telebirr",
        data={"csrf_token": csrf, "step": "confirm", "otp": "123456"},
        follow_redirects=False,
    )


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

    # Packages visible before verify, but purchase gated
    assert client.get("/packages").status_code == 200
    blocked = client.get("/packages/monthly/confirm", follow_redirects=False)
    assert blocked.status_code == 302
    assert "/verify" in blocked.headers["Location"]

    verify_identity(client, app)

    confirm = client.get("/packages/monthly/confirm")
    assert confirm.status_code == 200
    assert b"2,000" in confirm.data or b"2000" in confirm.data
    csrf = csrf_from(confirm.get_data(as_text=True))

    buy = client.post(
        "/packages/monthly/buy",
        data={"csrf_token": csrf, "confirm": "1"},
        follow_redirects=False,
    )
    assert buy.status_code == 302
    assert "/billing" in buy.headers["Location"]

    with app.app_context():
        from services import auth_service, subscription_service

        user = auth_service.get_user_by_email("natnael@ezn.com")
        assert user["remaining_minutes"] == 300
        assert user["subscription_plan"] == "Monthly"
        txs = subscription_service.list_transactions(user["id"])
        assert len(txs) == 1
        assert txs[0]["type"] == "subscription"
        assert txs[0]["status"] == "completed"
        assert txs[0]["minutes"] == 300
        assert txs[0]["amount"] == 2000

    # Stack a second purchase
    confirm = client.get("/packages/daily/confirm")
    csrf = csrf_from(confirm.get_data(as_text=True))
    client.post(
        "/packages/daily/buy",
        data={"csrf_token": csrf, "confirm": "1"},
        follow_redirects=False,
    )
    with app.app_context():
        from services import auth_service

        user = auth_service.get_user_by_email("natnael@ezn.com")
        assert user["remaining_minutes"] == 310
        assert user["subscription_plan"] == "Daily"

    billing = client.get("/billing")
    assert billing.status_code == 200
    assert b"EZN-SUB-" in billing.data

    print("ALL SUBSCRIPTION SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
