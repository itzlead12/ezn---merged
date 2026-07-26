"""Quick smoke test for Feature 1 — Authentication."""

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
    assert match, "CSRF token missing from form"
    return match.group(1)


def main() -> None:
    db_path = make_temp_database()

    app = create_app()
    app.config["DATABASE_PATH"] = str(db_path)
    app.config["TESTING"] = True

    with app.app_context():
        from db import init_db

        init_db()

    client = app.test_client()

    assert client.get("/").status_code == 200

    register_page = client.get("/register")
    assert register_page.status_code == 200
    csrf = csrf_from(register_page.get_data(as_text=True))

    response = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "full_name": "Test User",
            "email": "test@ezn.com",
            "username": "testuser",
            "phone_number": "0912345678",
            "password": "password123",
            "confirm_password": "password123",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302, response.get_data(as_text=True)[:400]
    assert "/verify/notice" in response.headers["Location"]

    login_page = client.get("/login")
    csrf = csrf_from(login_page.get_data(as_text=True))
    response = client.post(
        "/login",
        data={
            "csrf_token": csrf,
            "email": "haileab@ezn.com",
            "password": "password123",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "/dashboard" in response.headers["Location"]

    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert b"Haileab" in dashboard.data

    client.get("/logout", follow_redirects=True)
    assert client.get("/forgot-password").status_code == 200

    # Token verify flow
    with app.app_context():
        from db import get_db
        from services import auth_service

        user = auth_service.get_user_by_email("test@ezn.com")
        assert user is not None
        # issue token again and consume via route
        from utils.security import generate_token, hash_token, token_expiry_iso

        raw = generate_token()
        db = get_db()
        db.execute(
            """
            INSERT INTO auth_tokens (user_id, token_hash, purpose, expires_at)
            VALUES (?, ?, 'verification', ?)
            """,
            (user["id"], hash_token(raw), token_expiry_iso()),
        )
        db.commit()

    response = client.get(f"/verify/{raw}", follow_redirects=False)
    assert response.status_code == 302
    assert "/dashboard" in response.headers["Location"]

    print("ALL AUTH SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
