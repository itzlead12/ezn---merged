"""
Telebirr mobile money verification.

Today: mock provider (09xxxxxxxx + fixed OTP).
Tomorrow: swap MockTelebirrProvider for a real API client without changing routes.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Protocol

from flask import current_app, session

from db import get_db
from utils.security import utc_now_iso

TELEBIRR_PHONE_RE = re.compile(r"^09\d{8}$")


class TelebirrProvider(Protocol):
    def request_otp(self, phone: str) -> tuple[bool, str | None]:
        """Start verification. Returns (ok, error_message)."""

    def confirm_otp(self, phone: str, otp: str) -> tuple[bool, str | None]:
        """Confirm OTP. Returns (ok, error_message)."""


@dataclass
class MockTelebirrProvider:
    """Hackathon mock — accepts any 09xxxxxxxx number; OTP is always 123456."""

    def request_otp(self, phone: str) -> tuple[bool, str | None]:
        if not TELEBIRR_PHONE_RE.fullmatch(phone):
            return False, "Telebirr number must be 10 digits starting with 09."
        return True, None

    def confirm_otp(self, phone: str, otp: str) -> tuple[bool, str | None]:
        if not TELEBIRR_PHONE_RE.fullmatch(phone):
            return False, "Telebirr number must be 10 digits starting with 09."
        expected = current_app.config.get("TELEBIRR_MOCK_OTP", "123456")
        if otp != expected:
            return False, "Invalid OTP. Please try again."
        return True, None


def get_provider() -> TelebirrProvider:
    return MockTelebirrProvider()


def validate_phone(phone: str) -> str | None:
    phone = phone.strip()
    if not TELEBIRR_PHONE_RE.fullmatch(phone):
        return "Telebirr number must be 10 digits starting with 09."
    return None


def phone_taken(phone: str, exclude_user_id: int) -> bool:
    row = get_db().execute(
        """
        SELECT id FROM users
        WHERE telebirr_phone = ? AND telebirr_verified = 1 AND id != ?
        """,
        (phone, exclude_user_id),
    ).fetchone()
    return row is not None


def start_verification(user: sqlite3.Row, phone: str) -> str | None:
    if user["telebirr_verified"]:
        return "Your Telebirr account is already verified."

    phone = phone.strip()
    err = validate_phone(phone)
    if err:
        return err

    if phone_taken(phone, user["id"]):
        return "This Telebirr number is already linked to another account."

    ok, provider_err = get_provider().request_otp(phone)
    if not ok:
        return provider_err or "Could not start Telebirr verification."

    session["telebirr_pending_phone"] = phone
    session["telebirr_otp_started_at"] = utc_now_iso()
    return None


def confirm_verification(user: sqlite3.Row, otp: str) -> str | None:
    if user["telebirr_verified"]:
        return "Your Telebirr account is already verified."

    phone = session.get("telebirr_pending_phone")
    if not phone:
        return "Start verification by entering your Telebirr number first."

    otp = (otp or "").strip()
    if not re.fullmatch(r"\d{6}", otp):
        return "Enter the 6-digit OTP."

    ok, provider_err = get_provider().confirm_otp(phone, otp)
    if not ok:
        return provider_err or "OTP verification failed."

    if phone_taken(phone, user["id"]):
        clear_pending()
        return "This Telebirr number is already linked to another account."

    db = get_db()
    db.execute(
        """
        UPDATE users
        SET telebirr_phone = ?,
            telebirr_verified = 1,
            phone_number = COALESCE(phone_number, ?),
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (phone, phone, user["id"]),
    )
    db.commit()
    clear_pending()
    return None


def clear_pending() -> None:
    session.pop("telebirr_pending_phone", None)
    session.pop("telebirr_otp_started_at", None)


def mask_phone(phone: str | None) -> str:
    if not phone or len(phone) < 4:
        return "—"
    return f"{phone[:2]}••••••{phone[-2:]}"
