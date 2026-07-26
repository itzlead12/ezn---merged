"""WebRTC calling: start, room, signaling, end, history."""

from __future__ import annotations

from flask import (
    Blueprint,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from services import auth_service, call_service, profile_service
from utils.decorators import email_verified_required, subscribed_required
from utils.security import validate_csrf

calls_bp = Blueprint("calls", __name__)


@calls_bp.route("/call/<int:user_id>", methods=["GET", "POST"])
@subscribed_required
def start(user_id: int):
    if request.method == "GET":
        # Confirm page avoids accidental navigations starting calls
        from services import contacts_service

        contact = contacts_service.get_contact(user_id, viewer_id=g.user["id"])
        if not contact:
            flash("That user is not available to call.", "error")
            return redirect(url_for("contacts.list_contacts"))
        return render_template(
            "user/call_confirm.html",
            contact=contact,
            avatar_url=profile_service.avatar_url(contact["profile_pic"]),
            initials=profile_service.initials_for(contact["full_name"]),
            user=g.user,
        )

    if not validate_csrf(request.form.get("csrf_token")):
        flash("Invalid session token. Please try again.", "error")
        return redirect(url_for("contacts.list_contacts"))

    call, error = call_service.start_call(g.user, user_id)
    if error:
        flash(error, "error")
        return redirect(url_for("contacts.list_contacts"))
    assert call is not None
    return redirect(url_for("calls.room", call_id=call["id"]))


@calls_bp.route("/call/room/<int:call_id>")
@email_verified_required
def room(call_id: int):
    call = call_service.get_call_for_participant(call_id, g.user["id"])
    if not call:
        flash("Call not found.", "error")
        return redirect(url_for("contacts.list_contacts"))

    if call["status"] != "ongoing":
        flash("This call has ended.", "info")
        return redirect(url_for("calls.history"))

    # Receiver may join without having minutes; caller was gated at start
    peer = call_service.peer_user(call, g.user["id"])
    is_caller = call["caller_id"] == g.user["id"]

    # Refresh caller minutes for timer (caller pays)
    payer = auth_service.get_user_by_id(call["caller_id"])
    remaining = int(payer["remaining_minutes"] if payer else 0)

    from services import webrtc_ice

    ice_servers = webrtc_ice.get_ice_servers()
    return render_template(
        "user/call_room.html",
        user=g.user,
        call=call,
        peer=peer,
        is_caller=is_caller,
        remaining_minutes=remaining,
        ice_servers=ice_servers,
        ice_has_turn=webrtc_ice.has_turn(ice_servers),
        peer_avatar=profile_service.avatar_url(peer["profile_pic"]) if peer else None,
        peer_initials=profile_service.initials_for(peer["full_name"] if peer else None),
    )


@calls_bp.route("/api/calls/<int:call_id>/signal", methods=["GET", "POST"])
@email_verified_required
def signal(call_id: int):
    if request.method == "GET":
        signals, error = call_service.poll_signals(call_id, g.user["id"])
        if error:
            return jsonify({"ok": False, "error": error}), 404
        call = call_service.get_call(call_id)
        status = call["status"] if call else "unknown"
        payload = {
            "ok": True,
            "signals": signals,
            "status": status,
            "connected_at": call["connected_at"] if call else None,
            "summary": None,
        }
        if call and status != "ongoing":
            payload["summary"] = call_service.call_summary(call)
        return jsonify(payload)

    data = request.get_json(silent=True) or {}
    error = call_service.post_signal(
        call_id,
        g.user["id"],
        str(data.get("type") or ""),
        data.get("payload"),
    )
    if error:
        return jsonify({"ok": False, "error": error}), 400
    return jsonify({"ok": True})


@calls_bp.route("/api/calls/<int:call_id>/connected", methods=["POST"])
@email_verified_required
def connected(call_id: int):
    error = call_service.mark_connected(call_id, g.user["id"])
    if error:
        return jsonify({"ok": False, "error": error}), 400
    return jsonify({"ok": True})


@calls_bp.route("/api/calls/<int:call_id>/end", methods=["POST"])
@email_verified_required
def end(call_id: int):
    data = request.get_json(silent=True)
    if data is None and request.data:
        import json

        try:
            data = json.loads(request.data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            data = {}
    data = data or {}
    reason = str(data.get("reason") or "completed")
    summary, error = call_service.end_call(call_id, g.user["id"], reason=reason)
    if error:
        return jsonify({"ok": False, "error": error}), 400
    refreshed = auth_service.get_user_by_id(g.user["id"])
    return jsonify(
        {
            "ok": True,
            "summary": summary,
            "remaining_minutes": refreshed["remaining_minutes"] if refreshed else 0,
        }
    )


@calls_bp.route("/api/calls/incoming")
@email_verified_required
def incoming():
    row = call_service.incoming_call(g.user["id"])
    if not row:
        return jsonify({"ok": True, "call": None})
    return jsonify(
        {
            "ok": True,
            "call": {
                "id": row["id"],
                "caller_name": row["caller_name"],
                "caller_username": row["caller_username"],
                "room_url": url_for("calls.room", call_id=row["id"]),
            },
        }
    )


@calls_bp.route("/calls")
@email_verified_required
def history():
    rows = call_service.list_history(g.user["id"])
    return render_template("user/call_history.html", user=g.user, calls=rows)
