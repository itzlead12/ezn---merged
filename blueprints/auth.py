"""Authentication routes: register, login, verify, reset, Google OAuth, logout."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from services import auth_service
from utils.rate_limit import clear_attempts, is_rate_limited, record_attempt
from utils.security import validate_csrf

auth_bp = Blueprint("auth", __name__)


def _rate_key(action: str) -> str:
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")
    ip = ip.split(",")[0].strip()
    identity = (request.form.get("email") or "").strip().lower()
    return f"{action}:{ip}:{identity}"


def _check_rate(action: str) -> bool:
    key = _rate_key(action)
    limited = is_rate_limited(
        key,
        current_app.config["AUTH_RATE_LIMIT_ATTEMPTS"],
        current_app.config["AUTH_RATE_LIMIT_WINDOW_SECONDS"],
    )
    if limited:
        flash("Too many attempts. Please wait a few minutes and try again.", "error")
    return limited


def _record_rate(action: str) -> None:
    record_attempt(_rate_key(action))


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        if not validate_csrf(request.form.get("csrf_token")):
            flash("Invalid session token. Please try again.", "error")
            return redirect(url_for("auth.register"))

        if _check_rate("register"):
            return redirect(url_for("auth.register"))
        _record_rate("register")

        user, error = auth_service.register_user(
            full_name=request.form.get("full_name", ""),
            email=request.form.get("email", ""),
            username=request.form.get("username", ""),
            password=request.form.get("password", ""),
            confirm_password=request.form.get("confirm_password", ""),
            phone_number=request.form.get("phone_number", ""),
            role=request.form.get("role", ""),
        )
        if error:
            flash(error, "error")
            return render_template("public/register.html", form=request.form)

        auth_service.create_session(user)
        flash(f'Welcome, {user["full_name"].split()[0]}! Account ready — no email check needed.', "success")
        return redirect(url_for("main.dashboard"))

    return render_template("public/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        if not validate_csrf(request.form.get("csrf_token")):
            flash("Invalid session token. Please try again.", "error")
            return redirect(url_for("auth.login"))

        if _check_rate("login"):
            return redirect(url_for("auth.login"))

        user, error = auth_service.authenticate(
            request.form.get("email", ""),
            request.form.get("password", ""),
        )
        if error:
            _record_rate("login")
            flash(error, "error")
            return render_template("public/login.html")

        clear_attempts(_rate_key("login"))
        auth_service.create_session(user)
        flash(f'Welcome back, {user["full_name"].split()[0]}!', "success")
        return redirect(url_for("main.dashboard"))

    return render_template("public/login.html")


@auth_bp.route("/logout")
def logout():
    auth_service.destroy_session()
    flash("Signed out successfully.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/verify/notice")
def verify_notice():
    # Signup email verification removed — keep route so old links don't 404.
    return redirect(url_for("main.dashboard" if g.user else "auth.login"))


@auth_bp.route("/verify/<token>")
def verify_email(token: str):
    # Legacy signup-verify links — accounts are usable without this step now.
    flash("Email verification is not required. You can sign in directly.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/verify/resend", methods=["POST"])
def resend_verification():
    flash(
        "Email verification is not required. Use Forgot password if you need a reset link.",
        "info",
    )
    return redirect(url_for("auth.login"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if g.user:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        if not validate_csrf(request.form.get("csrf_token")):
            flash("Invalid session token. Please try again.", "error")
            return redirect(url_for("auth.forgot_password"))

        if _check_rate("forgot"):
            return redirect(url_for("auth.forgot_password"))
        _record_rate("forgot")

        email = request.form.get("email", "").strip().lower()
        user = auth_service.get_user_by_email(email) if email else None

        # Anti-enumeration: same response whether or not the account exists
        flash(
            "If an account exists for that email, a reset link has been sent "
            "(expires in 30 minutes).",
            "info",
        )

        if user and user["password_hash"]:
            sent = auth_service.issue_and_send_token(user, purpose="reset")
            if not sent:
                flash(
                    "We could not reach the email service. Try again shortly.",
                    "warning",
                )

        return redirect(url_for("auth.login"))

    return render_template("public/forgot_password.html")


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    user, error = auth_service.peek_token(token, purpose="reset")
    if error:
        flash(error, "error")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        if not validate_csrf(request.form.get("csrf_token")):
            flash("Invalid session token. Please try again.", "error")
            return redirect(url_for("auth.reset_password", token=token))

        pwd_error = auth_service.reset_password_with_token(
            token,
            request.form.get("password", ""),
            request.form.get("confirm_password", ""),
        )
        if pwd_error:
            flash(pwd_error, "error")
            return render_template("public/reset_password.html", token=token)

        flash("Password updated. You can sign in now.", "success")
        return redirect(url_for("auth.login"))

    return render_template("public/reset_password.html", token=token)


@auth_bp.route("/auth/google")
def google_login():
    if not current_app.config.get("GOOGLE_OAUTH_ENABLED"):
        flash("Google sign-in is not configured yet.", "warning")
        return redirect(url_for("auth.login"))

    oauth = current_app.extensions["oauth"]
    redirect_uri = url_for("auth.google_callback", _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@auth_bp.route("/auth/google/callback")
def google_callback():
    if not current_app.config.get("GOOGLE_OAUTH_ENABLED"):
        flash("Google sign-in is not configured yet.", "warning")
        return redirect(url_for("auth.login"))

    try:
        oauth = current_app.extensions["oauth"]
        token = oauth.google.authorize_access_token()
        userinfo = token.get("userinfo") or {}
        google_id = userinfo.get("sub")
        email = (userinfo.get("email") or "").strip().lower()
        full_name = (userinfo.get("name") or "").strip()
        picture = userinfo.get("picture") or ""

        if not google_id or not email:
            flash("Could not retrieve your Google account details.", "error")
            return redirect(url_for("auth.login"))

        user = auth_service.upsert_google_user(
            google_id=google_id,
            email=email,
            full_name=full_name,
            picture=picture,
        )
        auth_service.create_session(user)
        flash(f'Welcome, {user["full_name"].split()[0]}!', "success")
        if not user["role"]:
            flash("Choose whether you are Deaf or Hearing so we can set your call tools.", "info")
            return redirect(url_for("profile.edit_profile"))
        return redirect(url_for("main.dashboard"))
    except Exception as exc:  # noqa: BLE001 — surface as user-friendly failure
        current_app.logger.exception("Google OAuth failed: %s", exc)
        flash("Google authentication failed. Please try again.", "error")
        return redirect(url_for("auth.login"))