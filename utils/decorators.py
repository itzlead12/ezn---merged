"""Route access control decorators."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable, TypeVar

from flask import flash, g, redirect, session, url_for

from db import get_db

F = TypeVar("F", bound=Callable[..., Any])


def login_required(view: F) -> F:
    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any):
        user_id = session.get("user_id")
        if not user_id:
            flash("Please sign in to continue.", "warning")
            return redirect(url_for("auth.login"))

        user = get_db().execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if not user:
            session.clear()
            flash("Session expired. Please sign in again.", "warning")
            return redirect(url_for("auth.login"))

        g.user = user
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]


def email_verified_required(view: F) -> F:
    """Legacy name — signup email verification is off; login is enough."""
    return login_required(view)


def identity_verified_required(view: F) -> F:
    """Requires Fayda + Telebirr (full verified tier)."""

    @wraps(view)
    @email_verified_required
    def wrapped(*args: Any, **kwargs: Any):
        if not g.user["fayda_verified"] or not g.user["telebirr_verified"]:
            flash("Complete Fayda and Telebirr verification to continue.", "warning")
            return redirect(url_for("verification.hub"))
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]


def subscribed_required(view: F) -> F:
    """Requires verified identity and remaining call minutes."""

    @wraps(view)
    @identity_verified_required
    def wrapped(*args: Any, **kwargs: Any):
        if (g.user["remaining_minutes"] or 0) <= 0:
            flash("Buy a package to start calling.", "warning")
            return redirect(url_for("subscriptions.packages"))
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]
