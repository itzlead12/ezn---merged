"""Smoke test for Feature 2 — User Profile."""

from __future__ import annotations

import re
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from _db_helpers import make_temp_database  # noqa: E402


def csrf_from(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "CSRF token missing"
    return match.group(1)


def login(client, email: str = "haileab@ezn.com", password: str = "password123") -> None:
    page = client.get("/login")
    csrf = csrf_from(page.get_data(as_text=True))
    response = client.post(
        "/login",
        data={"csrf_token": csrf, "email": email, "password": password},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "/dashboard" in response.headers["Location"]


def main() -> None:
    db_path = make_temp_database()

    app = create_app()
    app.config["DATABASE_PATH"] = str(db_path)
    app.config["TESTING"] = True
    app.config["UPLOAD_FOLDER"] = str(ROOT / "static" / "uploads" / "avatars")

    with app.app_context():
        from db import init_db

        init_db()

    client = app.test_client()
    login(client)

    assert client.get("/profile").status_code == 200
    edit = client.get("/profile/edit")
    assert edit.status_code == 200
    csrf = csrf_from(edit.get_data(as_text=True))

    response = client.post(
        "/profile/edit",
        data={
            "csrf_token": csrf,
            "full_name": "Haileab Updated",
            "username": "haileab",
            "phone_number": "0911223344",
            "bio": "Building EZN frontend",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "/profile" in response.headers["Location"]

    profile = client.get("/profile")
    body = profile.get_data(as_text=True)
    assert "Haileab Updated" in body
    assert "Building EZN frontend" in body
    assert "0911223344" in body

    # Avatar upload
    edit = client.get("/profile/edit")
    csrf = csrf_from(edit.get_data(as_text=True))
    img = Image.new("RGB", (800, 600), color=(59, 117, 95))
    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    response = client.post(
        "/profile/avatar",
        data={
            "csrf_token": csrf,
            "avatar": (buf, "avatar.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        from services import auth_service

        user = auth_service.get_user_by_email("haileab@ezn.com")
        assert user is not None
        assert user["profile_pic"]
        assert user["profile_pic"].endswith(".webp")
        stored = ROOT / "static" / user["profile_pic"]
        assert stored.is_file()

    # Password change
    pwd_page = client.get("/profile/password")
    assert pwd_page.status_code == 200
    csrf = csrf_from(pwd_page.get_data(as_text=True))
    response = client.post(
        "/profile/password",
        data={
            "csrf_token": csrf,
            "current_password": "password123",
            "new_password": "password456",
            "confirm_password": "password456",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    client.get("/logout")
    login(client, password="password456")

    print("ALL PROFILE SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
