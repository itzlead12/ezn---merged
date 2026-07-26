"""
Fayda national ID verification.

Today: mock provider (format check + fixed OTP).
Tomorrow: swap MockFaydaProvider for a real API client without changing routes.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Protocol

from flask import current_app, session

from db import get_db
from utils.security import utc_now_iso

FAYDA_ID_RE = re.compile(r"^8\d{11}$")


class FaydaProvider(Protocol):
    def request_otp(self, fayda_id: str) -> tuple[bool, str | None]:
        """Start verification. Returns (ok, error_message)."""

    def confirm_otp(self, fayda_id: str, otp: str) -> tuple[bool, str | None]:
        """Confirm OTP. Returns (ok, error_message)."""


@dataclass
class MockFaydaProvider:
    """Hackathon mock — accepts any valid-format ID; OTP is always 123456."""

    def request_otp(self, fayda_id: str) -> tuple[bool, str | None]:
        if not FAYDA_ID_RE.fullmatch(fayda_id):
            return False, "Fayda ID must be 12 digits and start with 8."
        # Real provider would call Fayda's OTP endpoint here.
        return True, None

    def confirm_otp(self, fayda_id: str, otp: str) -> tuple[bool, str | None]:
        if not FAYDA_ID_RE.fullmatch(fayda_id):
            return False, "Fayda ID must be 12 digits and start with 8."
        expected = current_app.config.get("FAYDA_MOCK_OTP", "123456")
        if otp != expected:
            return False, "Invalid OTP. Please try again."
        return True, None


def get_provider() -> FaydaProvider:
    # Single switch point for real API integration later.
    return MockFaydaProvider()


def validate_fayda_id(fayda_id: str) -> str | None:
    fayda_id = fayda_id.strip()
    if not FAYDA_ID_RE.fullmatch(fayda_id):
        return "Fayda ID must be 12 digits and start with 8."
    return None


def fayda_id_taken(fayda_id: str, exclude_user_id: int) -> bool:
    row = get_db().execute(
        """
        SELECT id FROM users
        WHERE fayda_id = ? AND fayda_verified = 1 AND id != ?
        """,
        (fayda_id, exclude_user_id),
    ).fetchone()
    return row is not None


def start_verification(user: sqlite3.Row, fayda_id: str) -> str | None:
    """Stage Fayda ID in session and request OTP. Returns error or None."""
    if user["fayda_verified"]:
        return "Your Fayda ID is already verified."

    fayda_id = fayda_id.strip()
    err = validate_fayda_id(fayda_id)
    if err:
        return err

    if fayda_id_taken(fayda_id, user["id"]):
        return "This Fayda ID is already linked to another account."

    ok, provider_err = get_provider().request_otp(fayda_id)
    if not ok:
        return provider_err or "Could not start Fayda verification."

    session["fayda_pending_id"] = fayda_id
    session["fayda_otp_started_at"] = utc_now_iso()
    return None


def confirm_verification(user: sqlite3.Row, otp: str) -> str | None:
    """Validate OTP and persist verified state. Returns error or None."""
    if user["fayda_verified"]:
        return "Your Fayda ID is already verified."

    fayda_id = session.get("fayda_pending_id")
    if not fayda_id:
        return "Start verification by entering your Fayda ID first."

    otp = (otp or "").strip()
    if not re.fullmatch(r"\d{6}", otp):
        return "Enter the 6-digit OTP."

    ok, provider_err = get_provider().confirm_otp(fayda_id, otp)
    if not ok:
        return provider_err or "OTP verification failed."

    if fayda_id_taken(fayda_id, user["id"]):
        clear_pending()
        return "This Fayda ID is already linked to another account."

    db = get_db()
    db.execute(
        """
        UPDATE users
        SET fayda_id = ?,
            fayda_verified = 1,
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (fayda_id, user["id"]),
    )
    db.commit()
    clear_pending()
    return None


def clear_pending() -> None:
    session.pop("fayda_pending_id", None)
    session.pop("fayda_otp_started_at", None)


def mask_fayda_id(fayda_id: str | None) -> str:
    if not fayda_id or len(fayda_id) < 4:
        return "—"
    return f"{fayda_id[:2]}••••••••{fayda_id[-2:]}"
