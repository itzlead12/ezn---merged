"""Identity & payment verification routes (Fayda + Telebirr)."""

from __future__ import annotations

from flask import (
    Blueprint,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from services import auth_service, fayda_service, telebirr_service
from utils.decorators import email_verified_required
from utils.rate_limit import is_rate_limited, record_attempt
from utils.security import validate_csrf

verification_bp = Blueprint("verification", __name__)


def _rate_key(action: str) -> str:
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")
    ip = ip.split(",")[0].strip()
    uid = session.get("user_id", "anon")
    return f"{action}:{ip}:{uid}"


@verification_bp.route("/verify")
@email_verified_required
def hub():
    user = g.user
    return render_template(
        "user/verify_hub.html",
        user=user,
        fayda_masked=fayda_service.mask_fayda_id(user["fayda_id"]),
        telebirr_masked=telebirr_service.mask_phone(user["telebirr_phone"]),
    )


@verification_bp.route("/verify/fayda", methods=["GET", "POST"])
@email_verified_required
def fayda():
    user = g.user

    if user["fayda_verified"]:
        flash("Fayda is already verified on your account.", "info")
        return redirect(url_for("verification.hub"))

    pending_id = session.get("fayda_pending_id")

    if request.method == "POST":
        if not validate_csrf(request.form.get("csrf_token")):
            flash("Invalid session token. Please try again.", "error")
            return redirect(url_for("verification.fayda"))

        step = request.form.get("step", "start")

        if step == "start":
            if is_rate_limited(_rate_key("fayda_start"), 5, 15 * 60):
                flash("Too many attempts. Please wait a few minutes.", "error")
                return redirect(url_for("verification.fayda"))
            record_attempt(_rate_key("fayda_start"))

            error = fayda_service.start_verification(
                user, request.form.get("fayda_id", "")
            )
            if error:
                flash(error, "error")
                return render_template(
                    "user/verify_fayda.html",
                    user=user,
                    step="start",
                    fayda_id=request.form.get("fayda_id", ""),
                )

            flash("OTP sent. For this demo, use code 123456.", "info")
            return redirect(url_for("verification.fayda"))

        if step == "confirm":
            if is_rate_limited(_rate_key("fayda_otp"), 8, 15 * 60):
                flash("Too many OTP attempts. Please wait a few minutes.", "error")
                return redirect(url_for("verification.fayda"))
            record_attempt(_rate_key("fayda_otp"))

            if not pending_id:
                flash("Enter your Fayda ID first.", "warning")
                return redirect(url_for("verification.fayda"))

            error = fayda_service.confirm_verification(
                user, request.form.get("otp", "")
            )
            if error:
                flash(error, "error")
                return render_template(
                    "user/verify_fayda.html",
                    user=user,
                    step="otp",
                    pending_id=pending_id,
                    pending_masked=fayda_service.mask_fayda_id(pending_id),
                )

            # Refresh session user for badges
            refreshed = auth_service.get_user_by_id(user["id"])
            if refreshed:
                g.user = refreshed

            flash("Fayda verified successfully.", "success")
            return redirect(url_for("profile.view_profile"))

        if step == "restart":
            fayda_service.clear_pending()
            return redirect(url_for("verification.fayda"))

    step = "otp" if pending_id else "start"
    return render_template(
        "user/verify_fayda.html",
        user=user,
        step=step,
        pending_id=pending_id,
        pending_masked=fayda_service.mask_fayda_id(pending_id) if pending_id else None,
    )


@verification_bp.route("/verify/telebirr", methods=["GET", "POST"])
@email_verified_required
def telebirr():
    user = g.user

    if user["telebirr_verified"]:
        flash("Telebirr is already verified on your account.", "info")
        return redirect(url_for("verification.hub"))

    pending_phone = session.get("telebirr_pending_phone")

    if request.method == "POST":
        if not validate_csrf(request.form.get("csrf_token")):
            flash("Invalid session token. Please try again.", "error")
            return redirect(url_for("verification.telebirr"))

        step = request.form.get("step", "start")

        if step == "start":
            if is_rate_limited(_rate_key("telebirr_start"), 5, 15 * 60):
                flash("Too many attempts. Please wait a few minutes.", "error")
                return redirect(url_for("verification.telebirr"))
            record_attempt(_rate_key("telebirr_start"))

            error = telebirr_service.start_verification(
                user, request.form.get("telebirr_phone", "")
            )
            if error:
                flash(error, "error")
                return render_template(
                    "user/verify_telebirr.html",
                    user=user,
                    step="start",
                    telebirr_phone=request.form.get("telebirr_phone", ""),
                )

            flash("OTP sent. For this demo, use code 123456.", "info")
            return redirect(url_for("verification.telebirr"))

        if step == "confirm":
            if is_rate_limited(_rate_key("telebirr_otp"), 8, 15 * 60):
                flash("Too many OTP attempts. Please wait a few minutes.", "error")
                return redirect(url_for("verification.telebirr"))
            record_attempt(_rate_key("telebirr_otp"))

            if not pending_phone:
                flash("Enter your Telebirr number first.", "warning")
                return redirect(url_for("verification.telebirr"))

            error = telebirr_service.confirm_verification(
                user, request.form.get("otp", "")
            )
            if error:
                flash(error, "error")
                return render_template(
                    "user/verify_telebirr.html",
                    user=user,
                    step="otp",
                    pending_phone=pending_phone,
                    pending_masked=telebirr_service.mask_phone(pending_phone),
                )

            refreshed = auth_service.get_user_by_id(user["id"])
            if refreshed:
                g.user = refreshed

            flash("Telebirr verified successfully.", "success")
            return redirect(url_for("profile.view_profile"))

        if step == "restart":
            telebirr_service.clear_pending()
            return redirect(url_for("verification.telebirr"))

    step = "otp" if pending_phone else "start"
    return render_template(
        "user/verify_telebirr.html",
        user=user,
        step=step,
        pending_phone=pending_phone,
        pending_masked=(
            telebirr_service.mask_phone(pending_phone) if pending_phone else None
        ),
    )
