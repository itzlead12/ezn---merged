"""Authenticated app shell routes (dashboard stub until Feature 2+)."""

from __future__ import annotations

from flask import Blueprint, g, redirect, render_template, url_for

from utils.decorators import email_verified_required

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    if g.get("user"):
        return redirect(url_for("main.dashboard"))
    return render_template("public/index.html")


@main_bp.route("/dashboard")
@email_verified_required
def dashboard():
    return render_template("user/dashboard.html", user=g.user)
