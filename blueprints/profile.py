"""Profile view, edit, avatar upload, and password change."""

from __future__ import annotations

from flask import (
    Blueprint,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from services import auth_service, profile_service
from utils.decorators import email_verified_required
from utils.security import validate_csrf

profile_bp = Blueprint("profile", __name__)


@profile_bp.route("/profile")
@email_verified_required
def view_profile():
    return render_template(
        "user/profile.html",
        user=g.user,
        avatar_url=profile_service.avatar_url(g.user["profile_pic"]),
        initials=profile_service.initials_for(g.user["full_name"]),
    )


@profile_bp.route("/profile/edit", methods=["GET", "POST"])
@email_verified_required
def edit_profile():
    user = g.user

    if request.method == "POST":
        if not validate_csrf(request.form.get("csrf_token")):
            flash("Invalid session token. Please try again.", "error")
            return redirect(url_for("profile.edit_profile"))

        error = profile_service.update_profile(
            user,
            full_name=request.form.get("full_name", ""),
            username=request.form.get("username", ""),
            phone_number=request.form.get("phone_number", ""),
            bio=request.form.get("bio", ""),
            role=request.form.get("role", ""),
        )
        if error:
            flash(error, "error")
            return render_template(
                "user/edit_profile.html",
                user=user,
                form=request.form,
                avatar_url=profile_service.avatar_url(user["profile_pic"]),
                initials=profile_service.initials_for(
                    request.form.get("full_name") or user["full_name"]
                ),
            )

        flash("Profile updated.", "success")
        return redirect(url_for("profile.view_profile"))

    return render_template(
        "user/edit_profile.html",
        user=user,
        avatar_url=profile_service.avatar_url(user["profile_pic"]),
        initials=profile_service.initials_for(user["full_name"]),
    )


@profile_bp.route("/profile/avatar", methods=["POST"])
@email_verified_required
def upload_avatar():
    if not validate_csrf(request.form.get("csrf_token")):
        flash("Invalid session token. Please try again.", "error")
        return redirect(url_for("profile.edit_profile"))

    _, error = profile_service.save_avatar(g.user, request.files.get("avatar"))
    if error:
        flash(error, "error")
    else:
        flash("Profile photo updated.", "success")
    return redirect(url_for("profile.edit_profile"))


@profile_bp.route("/profile/avatar/remove", methods=["POST"])
@email_verified_required
def remove_avatar():
    if not validate_csrf(request.form.get("csrf_token")):
        flash("Invalid session token. Please try again.", "error")
        return redirect(url_for("profile.edit_profile"))

    profile_service.remove_avatar(g.user)
    flash("Profile photo removed.", "info")
    return redirect(url_for("profile.edit_profile"))


@profile_bp.route("/profile/password", methods=["GET", "POST"])
@email_verified_required
def change_password():
    user = g.user
    has_password = bool(user["password_hash"])

    if request.method == "POST":
        if not validate_csrf(request.form.get("csrf_token")):
            flash("Invalid session token. Please try again.", "error")
            return redirect(url_for("profile.change_password"))

        error = profile_service.change_password(
            user,
            current_password=request.form.get("current_password", ""),
            new_password=request.form.get("new_password", ""),
            confirm_password=request.form.get("confirm_password", ""),
        )
        if error:
            flash(error, "error")
            return render_template(
                "user/change_password.html",
                user=user,
                has_password=has_password,
            )

        flash("Password updated.", "success")
        # Refresh g.user hash for subsequent checks in same request cycle
        refreshed = auth_service.get_user_by_id(user["id"])
        if refreshed:
            g.user = refreshed
        return redirect(url_for("profile.view_profile"))

    return render_template(
        "user/change_password.html",
        user=user,
        has_password=has_password,
    )
