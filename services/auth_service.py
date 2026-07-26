"""Authentication business logic — tokens, sessions, user creation."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from flask import current_app, session
from werkzeug.security import generate_password_hash

from db import get_db
from services.email_service import send_auth_email
from utils.security import (
    generate_token,
    hash_token,
    is_expired,
    token_expiry_iso,
    utc_now_iso,
    validate_email,
    validate_password,
    validate_username,
    verify_password,
)

USER_ROLES = frozenset({"deaf", "hearing"})


def normalize_role(role: str | None) -> str | None:
    value = (role or "").strip().lower()
    if value in USER_ROLES:
        return value
    return None


def create_session(user: sqlite3.Row | dict[str, Any]) -> None:
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["user_name"] = user["full_name"]
    session["user_email"] = user["email"]
    role = user["role"] if "role" in user.keys() else None
    if role:
        session["user_role"] = role
    if user["profile_pic"]:
        session["user_avatar"] = user["profile_pic"]


def destroy_session() -> None:
    session.clear()


def get_user_by_id(user_id: int) -> sqlite3.Row | None:
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def get_user_by_email(email: str) -> sqlite3.Row | None:
    return get_db().execute(
        "SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email,)
    ).fetchone()


def register_user(
    *,
    full_name: str,
    email: str,
    username: str,
    password: str,
    confirm_password: str,
    phone_number: str = "",
    role: str = "",
) -> tuple[sqlite3.Row | None, str | None]:
    full_name = full_name.strip()
    email = email.strip().lower()
    username = username.strip().lower()
    phone_number = phone_number.strip()
    role_value = normalize_role(role)

    if not all([full_name, email, username, password, confirm_password]):
        return None, "All required fields must be filled."

    if len(full_name) < 2 or len(full_name) > 100:
        return None, "Full name must be between 2 and 100 characters."

    if not validate_email(email):
        return None, "Enter a valid email address."

    if not role_value:
        return None, "Choose whether you are Deaf or Hearing — this sets your call tools."

    username_err = validate_username(username)
    if username_err:
        return None, username_err

    password_err = validate_password(password)
    if password_err:
        return None, password_err

    if password != confirm_password:
        return None, "Passwords do not match."

    if phone_number and not re.fullmatch(r"09\d{8}", phone_number):
        return None, "Phone must be a 10-digit Ethiopian number starting with 09."

    db = get_db()
    if db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
        return None, "An account with this email already exists."

    if db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
        return None, "That username is already taken."

    cur = db.execute(
        """
        INSERT INTO users (
            full_name, email, username, phone_number, password_hash, email_verified, role
        ) VALUES (?, ?, ?, ?, ?, 1, ?)
        """,
        (
            full_name,
            email,
            username,
            phone_number or None,
            generate_password_hash(password),
            role_value,
        ),
    )
    db.commit()
    user = get_user_by_id(cur.lastrowid)
    assert user is not None
    # Email is only used for password reset — no signup verification step.
    return user, None


def authenticate(email: str, password: str) -> tuple[sqlite3.Row | None, str | None]:
    email = email.strip().lower()
    # Always hash-check a dummy when user missing to reduce timing oracle noise
    dummy_hash = generate_password_hash("timing-dummy")
    user = get_user_by_email(email)

    password_hash = user["password_hash"] if user else dummy_hash
    valid = verify_password(password_hash, password)

    if not user or not valid:
        return None, "Invalid email or password."

    if not user["password_hash"]:
        return None, "This account uses Google sign-in. Continue with Google."

    return user, None


def issue_and_send_token(user: sqlite3.Row, *, purpose: str) -> bool:
    """Create a single-use token and email the link. Returns send success."""
    db = get_db()
    # Invalidate outstanding tokens of the same purpose
    db.execute(
        """
        UPDATE auth_tokens
        SET used_at = ?
        WHERE user_id = ? AND purpose = ? AND used_at IS NULL
        """,
        (utc_now_iso(), user["id"], purpose),
    )

    raw = generate_token()
    db.execute(
        """
        INSERT INTO auth_tokens (user_id, token_hash, purpose, expires_at)
        VALUES (?, ?, ?, ?)
        """,
        (user["id"], hash_token(raw), purpose, token_expiry_iso()),
    )
    db.commit()

    base = current_app.config["BASE_URL"]
    if purpose == "verification":
        link = f"{base}/verify/{raw}"
        email_type = "verification"
    else:
        link = f"{base}/reset-password/{raw}"
        email_type = "reset"

    return send_auth_email(
        email=user["email"],
        full_name=user["full_name"],
        email_type=email_type,
        link=link,
    )


def _lookup_token(raw_token: str, *, purpose: str) -> sqlite3.Row | None:
    if not raw_token or len(raw_token) > 200:
        return None
    return get_db().execute(
        """
        SELECT t.*, u.email, u.full_name, u.email_verified
        FROM auth_tokens t
        JOIN users u ON u.id = t.user_id
        WHERE t.token_hash = ? AND t.purpose = ?
        """,
        (hash_token(raw_token), purpose),
    ).fetchone()


def peek_token(raw_token: str, *, purpose: str) -> tuple[sqlite3.Row | None, str | None]:
    """Validate a token without consuming it (used for reset form display)."""
    row = _lookup_token(raw_token, purpose=purpose)
    if not row or row["used_at"] is not None or is_expired(row["expires_at"]):
        return None, "Invalid or expired link."
    return get_user_by_id(row["user_id"]), None


def consume_token(raw_token: str, *, purpose: str) -> tuple[sqlite3.Row | None, str | None]:
    db = get_db()
    row = _lookup_token(raw_token, purpose=purpose)
    if not row or row["used_at"] is not None or is_expired(row["expires_at"]):
        return None, "Invalid or expired link."

    db.execute(
        "UPDATE auth_tokens SET used_at = ? WHERE id = ?",
        (utc_now_iso(), row["id"]),
    )

    if purpose == "verification":
        db.execute(
            """
            UPDATE users
            SET email_verified = 1, updated_at = datetime('now')
            WHERE id = ?
            """,
            (row["user_id"],),
        )

    db.commit()
    return get_user_by_id(row["user_id"]), None


def reset_password_with_token(
    raw_token: str,
    password: str,
    confirm_password: str,
) -> str | None:
    """Validate password, then consume token and update hash atomically."""
    err = validate_password(password)
    if err:
        return err
    if password != confirm_password:
        return "Passwords do not match."

    db = get_db()
    row = _lookup_token(raw_token, purpose="reset")
    if not row or row["used_at"] is not None or is_expired(row["expires_at"]):
        return "Invalid or expired link."

    db.execute(
        """
        UPDATE users
        SET password_hash = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (generate_password_hash(password), row["user_id"]),
    )
    db.execute(
        "UPDATE auth_tokens SET used_at = ? WHERE id = ?",
        (utc_now_iso(), row["id"]),
    )
    db.execute(
        """
        UPDATE auth_tokens
        SET used_at = ?
        WHERE user_id = ? AND purpose = 'reset' AND used_at IS NULL
        """,
        (utc_now_iso(), row["user_id"]),
    )
    db.commit()
    return None


def upsert_google_user(
    *,
    google_id: str,
    email: str,
    full_name: str,
    picture: str = "",
) -> sqlite3.Row:
    email = email.strip().lower()
    full_name = (full_name or email.split("@")[0]).strip()
    db = get_db()

    user = db.execute(
        "SELECT * FROM users WHERE google_id = ?", (google_id,)
    ).fetchone()
    if user:
        if picture and user["profile_pic"] != picture:
            db.execute(
                """
                UPDATE users
                SET profile_pic = ?, email_verified = 1, updated_at = datetime('now')
                WHERE id = ?
                """,
                (picture, user["id"]),
            )
            db.commit()
            user = get_user_by_id(user["id"])
        elif not user["email_verified"]:
            db.execute(
                "UPDATE users SET email_verified = 1, updated_at = datetime('now') WHERE id = ?",
                (user["id"],),
            )
            db.commit()
            user = get_user_by_id(user["id"])
        assert user is not None
        return user

    by_email = get_user_by_email(email)
    if by_email:
        db.execute(
            """
            UPDATE users
            SET google_id = ?,
                profile_pic = COALESCE(NULLIF(?, ''), profile_pic),
                email_verified = 1,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (google_id, picture, by_email["id"]),
        )
        db.commit()
        user = get_user_by_id(by_email["id"])
        assert user is not None
        return user

    # Generate a unique username from email local-part
    base = re.sub(r"[^a-z0-9_]", "", email.split("@")[0].lower())[:20] or "user"
    username = base
    suffix = 1
    while db.execute(
        "SELECT id FROM users WHERE username = ?", (username,)
    ).fetchone():
        username = f"{base}{suffix}"
        suffix += 1

    cur = db.execute(
        """
        INSERT INTO users (
            full_name, email, username, password_hash, google_id,
            profile_pic, email_verified
        ) VALUES (?, ?, ?, '', ?, ?, 1)
        """,
        (full_name, email, username, google_id, picture or None),
    )
    db.commit()
    user = get_user_by_id(cur.lastrowid)
    assert user is not None
    return user
