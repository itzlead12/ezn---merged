"""Contacts list and search."""

from __future__ import annotations

from flask import Blueprint, g, render_template, request

from services import contacts_service, profile_service
from utils.decorators import email_verified_required

contacts_bp = Blueprint("contacts", __name__)


@contacts_bp.route("/contacts")
@email_verified_required
def list_contacts():
    try:
        page = int(request.args.get("page", 1))
    except (TypeError, ValueError):
        page = 1

    result = contacts_service.search_contacts(
        viewer_id=g.user["id"],
        query=request.args.get("q", ""),
        page=page,
    )

    cards = [
        {
            "user": u,
            "avatar_url": profile_service.avatar_url(u["profile_pic"]),
            "initials": profile_service.initials_for(u["full_name"]),
        }
        for u in result.users
    ]

    return render_template(
        "user/contacts.html",
        user=g.user,
        result=result,
        cards=cards,
        can_call=(g.user["remaining_minutes"] or 0) > 0
        and bool(g.user["fayda_verified"] and g.user["telebirr_verified"]),
    )
