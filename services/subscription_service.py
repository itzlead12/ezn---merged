"""
Subscription packages and mock Telebirr payment.

Minutes stack on purchase (do not expire in this demo).
Plan label updates to the latest package bought; expiry is informational only.
"""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from db import get_db


@dataclass(frozen=True)
class Package:
    slug: str
    name: str
    minutes: int
    price_etb: int
    duration_days: int
    blurb: str
    featured: bool = False


PACKAGES: tuple[Package, ...] = (
    Package(
        slug="daily",
        name="Daily",
        minutes=10,
        price_etb=100,
        duration_days=1,
        blurb="Quick sessions — try a call today.",
    ),
    Package(
        slug="weekly",
        name="Weekly",
        minutes=60,
        price_etb=500,
        duration_days=7,
        blurb="Best for regular check-ins.",
    ),
    Package(
        slug="monthly",
        name="Monthly",
        minutes=300,
        price_etb=2000,
        duration_days=30,
        blurb="Serious usage for teams and clinics.",
        featured=True,
    ),
    Package(
        slug="enterprise",
        name="Enterprise",
        minutes=9999,
        price_etb=9999,
        duration_days=365,
        blurb="Near-unlimited minutes for institutions.",
    ),
)

PACKAGE_BY_SLUG = {p.slug: p for p in PACKAGES}


def get_package(slug: str) -> Package | None:
    return PACKAGE_BY_SLUG.get(slug)


def list_packages() -> tuple[Package, ...]:
    return PACKAGES


def _new_reference() -> str:
    return f"EZN-SUB-{uuid.uuid4().hex[:12].upper()}"


def _expiry_iso(days: int) -> str:
    expires = datetime.now(timezone.utc) + timedelta(days=days)
    return expires.strftime("%Y-%m-%d %H:%M:%S")


def purchase_package(user: sqlite3.Row, slug: str) -> tuple[str | None, str | None]:
    """
    Mock Telebirr payment: add minutes immediately and record a transaction.
    Returns (reference, error).
    """
    if not user["telebirr_verified"]:
        return None, "Link Telebirr before purchasing a package."

    package = get_package(slug)
    if not package:
        return None, "Unknown package."

    reference = _new_reference()
    db = get_db()

    try:
        db.execute("BEGIN")
        db.execute(
            """
            INSERT INTO transactions (
                user_id, type, amount, minutes, description, reference, status
            ) VALUES (?, 'subscription', ?, ?, ?, ?, 'completed')
            """,
            (
                user["id"],
                float(package.price_etb),
                package.minutes,
                f"{package.name} plan — {package.minutes} minutes via Telebirr",
                reference,
            ),
        )
        db.execute(
            """
            UPDATE users
            SET remaining_minutes = remaining_minutes + ?,
                subscription_plan = ?,
                subscription_expires_at = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                package.minutes,
                package.name,
                _expiry_iso(package.duration_days),
                user["id"],
            ),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return None, "Payment could not be completed. Please try again."

    return reference, None


def list_transactions(user_id: int, limit: int = 20) -> list[sqlite3.Row]:
    return get_db().execute(
        """
        SELECT * FROM transactions
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (user_id, limit),
    ).fetchall()
