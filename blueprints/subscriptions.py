"""Subscription packages and purchase history."""

from __future__ import annotations

import uuid
from datetime import datetime

from flask import (
    Blueprint,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from services import auth_service, subscription_service
from utils.decorators import email_verified_required, identity_verified_required
from utils.security import validate_csrf

subscriptions_bp = Blueprint("subscriptions", __name__)


@subscriptions_bp.route("/packages")
@email_verified_required
def packages():
    user = g.user
    return render_template(
        "user/packages.html",
        user=user,
        packages=subscription_service.list_packages(),
        can_purchase=bool(user["fayda_verified"] and user["telebirr_verified"]),
    )


@subscriptions_bp.route("/packages/<slug>/buy", methods=["POST"])
@identity_verified_required
def buy(slug: str):
    if not validate_csrf(request.form.get("csrf_token")):
        flash("Invalid session token. Please try again.", "error")
        return redirect(url_for("subscriptions.packages"))

    package = subscription_service.get_package(slug)
    if not package:
        flash("Unknown package.", "error")
        return redirect(url_for("subscriptions.packages"))

    # Confirmation step via query/form flag
    if request.form.get("confirm") != "1":
        return redirect(url_for("subscriptions.confirm", slug=slug))

    reference, error = subscription_service.purchase_package(g.user, slug)
    if error:
        flash(error, "error")
        if "Telebirr" in error:
            return redirect(url_for("verification.telebirr"))
        return redirect(url_for("subscriptions.packages"))

    refreshed = auth_service.get_user_by_id(g.user["id"])
    if refreshed:
        g.user = refreshed

    flash(
        f"{package.name} activated — {package.minutes} minutes added. Ref {reference}.",
        "success",
    )
    return redirect(url_for("subscriptions.history"))


@subscriptions_bp.route("/packages/<slug>/confirm", methods=["GET"])
@identity_verified_required
def confirm(slug: str):
    package = subscription_service.get_package(slug)
    if not package:
        flash("Unknown package.", "error")
        return redirect(url_for("subscriptions.packages"))
    return render_template(
        "user/package_confirm.html",
        user=g.user,
        package=package,
        out_trade_no=uuid.uuid4().hex[:10].upper(),
        timestamp=datetime.now().strftime("%Y-%m-%d %H:%M"),
        linked_phone=(g.user["telebirr_phone"] or "")[2:]
        if g.user["telebirr_phone"]
        else "",
    )


@subscriptions_bp.route("/billing")
@email_verified_required
def history():
    txs = subscription_service.list_transactions(g.user["id"])
    return render_template(
        "user/billing.html",
        user=g.user,
        transactions=txs,
    )
