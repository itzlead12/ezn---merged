"""Call lifecycle, minute billing, and WebRTC signaling storage."""

from __future__ import annotations

import json
import math
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from db import get_db
from services import contacts_service
from utils.security import utc_now_iso

VALID_SIGNAL_TYPES = frozenset(
    {"offer", "answer", "ice", "hangup", "caption", "avatar"}
)

# Unanswered / abandoned rings auto-close so pairs can call again
RING_TIMEOUT_SECONDS = 90


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def expire_stale_calls(pair_caller_id: int | None = None, pair_receiver_id: int | None = None) -> None:
    """Mark unanswered ongoing rings as missed so signaling does not hang forever."""
    db = get_db()
    now = datetime.now(timezone.utc)
    query = "SELECT * FROM calls WHERE status = 'ongoing' AND connected_at IS NULL"
    params: list[Any] = []
    if pair_caller_id is not None and pair_receiver_id is not None:
        query += """
          AND (
            (caller_id = ? AND receiver_id = ?)
            OR (caller_id = ? AND receiver_id = ?)
          )
        """
        params.extend(
            [pair_caller_id, pair_receiver_id, pair_receiver_id, pair_caller_id]
        )
    rows = db.execute(query, params).fetchall()
    for call in rows:
        started = _parse_dt(call["started_at"]) or _parse_dt(call["created_at"])
        if not started:
            continue
        age = (now - started).total_seconds()
        if age < RING_TIMEOUT_SECONDS:
            continue
        end_call(call["id"], call["caller_id"], reason="missed")


def get_call(call_id: int) -> sqlite3.Row | None:
    return get_db().execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()


def get_call_for_participant(call_id: int, user_id: int) -> sqlite3.Row | None:
    return get_db().execute(
        """
        SELECT * FROM calls
        WHERE id = ? AND (caller_id = ? OR receiver_id = ?)
        """,
        (call_id, user_id, user_id),
    ).fetchone()


def peer_user(call: sqlite3.Row, viewer_id: int) -> sqlite3.Row | None:
    peer_id = call["receiver_id"] if call["caller_id"] == viewer_id else call["caller_id"]
    return get_db().execute(
        """
        SELECT id, full_name, username, email, profile_pic
        FROM users WHERE id = ?
        """,
        (peer_id,),
    ).fetchone()


def start_call(caller: sqlite3.Row, receiver_id: int) -> tuple[sqlite3.Row | None, str | None]:
    if (caller["remaining_minutes"] or 0) <= 0:
        return None, "You need minutes to start a call."

    contact = contacts_service.get_contact(receiver_id, viewer_id=caller["id"])
    if not contact:
        return None, "That user is not available to call."

    db = get_db()
    expire_stale_calls(caller["id"], receiver_id)
    # Avoid stacking duplicate ringing calls between the same pair
    existing = db.execute(
        """
        SELECT * FROM calls
        WHERE status = 'ongoing'
          AND (
            (caller_id = ? AND receiver_id = ?)
            OR (caller_id = ? AND receiver_id = ?)
          )
        ORDER BY id DESC LIMIT 1
        """,
        (caller["id"], receiver_id, receiver_id, caller["id"]),
    ).fetchone()
    if existing:
        # Same caller reopening a ring: wipe stale signals so a fresh offer works.
        if existing["caller_id"] == caller["id"] and not existing["connected_at"]:
            db.execute("DELETE FROM call_signals WHERE call_id = ?", (existing["id"],))
            db.commit()
            return existing, None
        # Peer "calling back" while the first ring is still open — end it and start fresh
        # so roles (caller/callee) match the new starter.
        if existing["caller_id"] != caller["id"] and not existing["connected_at"]:
            end_call(existing["id"], caller["id"], reason="missed")
        elif existing["connected_at"]:
            return None, "You already have an active call with this user."
        else:
            return existing, None

    cur = db.execute(
        """
        INSERT INTO calls (caller_id, receiver_id, status, started_at)
        VALUES (?, ?, 'ongoing', ?)
        """,
        (caller["id"], receiver_id, utc_now_iso()),
    )
    db.commit()
    call = get_call(cur.lastrowid)
    return call, None


def mark_connected(call_id: int, user_id: int) -> str | None:
    call = get_call_for_participant(call_id, user_id)
    if not call:
        return "Call not found."
    if call["status"] != "ongoing":
        return "Call is already finished."
    if call["connected_at"]:
        return None
    db = get_db()
    db.execute(
        "UPDATE calls SET connected_at = ? WHERE id = ? AND connected_at IS NULL",
        (utc_now_iso(), call_id),
    )
    db.commit()
    return None


def post_signal(
    call_id: int,
    sender_id: int,
    signal_type: str,
    payload: Any,
) -> str | None:
    if signal_type not in VALID_SIGNAL_TYPES:
        return "Invalid signal type."
    call = get_call_for_participant(call_id, sender_id)
    if not call:
        return "Call not found."
    if call["status"] != "ongoing" and signal_type != "hangup":
        return "Call is already finished."

    try:
        body = json.dumps(payload)
    except (TypeError, ValueError):
        return "Invalid signal payload."

    if len(body) > 200_000:
        return "Signal payload too large."

    db = get_db()
    db.execute(
        """
        INSERT INTO call_signals (call_id, sender_id, signal_type, payload)
        VALUES (?, ?, ?, ?)
        """,
        (call_id, sender_id, signal_type, body),
    )
    db.commit()
    return None


def poll_signals(call_id: int, viewer_id: int) -> tuple[list[dict[str, Any]], str | None]:
    call = get_call_for_participant(call_id, viewer_id)
    if not call:
        return [], "Call not found."

    # Auto-expire abandoned rings while peers are polling
    if call["status"] == "ongoing" and not call["connected_at"]:
        started = _parse_dt(call["started_at"])
        if started and (datetime.now(timezone.utc) - started).total_seconds() > RING_TIMEOUT_SECONDS:
            end_call(call_id, viewer_id, reason="missed")
            call = get_call(call_id) or call

    db = get_db()
    rows = db.execute(
        """
        SELECT id, sender_id, signal_type, payload, created_at
        FROM call_signals
        WHERE call_id = ? AND sender_id != ? AND consumed = 0
        ORDER BY id ASC
        LIMIT 50
        """,
        (call_id, viewer_id),
    ).fetchall()

    ids = [r["id"] for r in rows]
    if ids:
        placeholders = ",".join("?" * len(ids))
        db.execute(
            f"UPDATE call_signals SET consumed = 1 WHERE id IN ({placeholders})",
            ids,
        )
        db.commit()

    signals = []
    for row in rows:
        try:
            payload = json.loads(row["payload"])
        except json.JSONDecodeError:
            payload = row["payload"]
        signals.append(
            {
                "id": row["id"],
                "type": row["signal_type"],
                "payload": payload,
                "sender_id": row["sender_id"],
            }
        )
    return signals, None


def end_call(
    call_id: int,
    user_id: int,
    *,
    reason: str = "completed",
) -> tuple[dict[str, Any] | None, str | None]:
    """
    End a call. If media connected, bill caller with ceil(seconds/60) minutes.
    """
    call = get_call_for_participant(call_id, user_id)
    if not call:
        return None, "Call not found."
    if call["status"] != "ongoing":
        return _summary(call), None

    ended = utc_now_iso()
    connected = _parse_dt(call["connected_at"])
    status = reason if reason in {"completed", "missed", "failed"} else "completed"
    duration_minutes = 0
    minutes_deducted = 0

    if connected:
        elapsed = max(0, (datetime.now(timezone.utc) - connected).total_seconds())
        duration_minutes = max(1, math.ceil(elapsed / 60))
        status = "completed"
    else:
        status = "missed" if reason != "failed" else "failed"

    db = get_db()
    try:
        db.execute("BEGIN")
        if duration_minutes > 0:
            caller = db.execute(
                "SELECT id, remaining_minutes FROM users WHERE id = ?",
                (call["caller_id"],),
            ).fetchone()
            assert caller is not None
            available = int(caller["remaining_minutes"] or 0)
            minutes_deducted = min(duration_minutes, available)
            db.execute(
                """
                UPDATE users
                SET remaining_minutes = remaining_minutes - ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (minutes_deducted, call["caller_id"]),
            )
            if minutes_deducted > 0:
                db.execute(
                    """
                    INSERT INTO transactions (
                        user_id, type, amount, minutes, description, reference, status
                    ) VALUES (?, 'usage', 0, ?, ?, ?, 'completed')
                    """,
                    (
                        call["caller_id"],
                        minutes_deducted,
                        f"Call #{call_id} — {minutes_deducted} min used",
                        f"EZN-CALL-{call_id}-{uuid.uuid4().hex[:8].upper()}",
                    ),
                )

        db.execute(
            """
            UPDATE calls
            SET status = ?,
                ended_at = ?,
                duration_minutes = ?,
                minutes_deducted = ?
            WHERE id = ?
            """,
            (status, ended, duration_minutes, minutes_deducted, call_id),
        )
        # Notify peer
        db.execute(
            """
            INSERT INTO call_signals (call_id, sender_id, signal_type, payload)
            VALUES (?, ?, 'hangup', ?)
            """,
            (call_id, user_id, json.dumps({"reason": status})),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return None, "Could not end the call."

    return _summary(get_call(call_id)), None


def _summary(call: sqlite3.Row | None) -> dict[str, Any] | None:
    if not call:
        return None
    return {
        "id": call["id"],
        "status": call["status"],
        "duration_minutes": call["duration_minutes"] or 0,
        "minutes_deducted": call["minutes_deducted"] or 0,
        "started_at": call["started_at"],
        "connected_at": call["connected_at"],
        "ended_at": call["ended_at"],
    }


def call_summary(call: sqlite3.Row | None) -> dict[str, Any] | None:
    return _summary(call)


def incoming_call(user_id: int) -> sqlite3.Row | None:
    expire_stale_calls()
    return get_db().execute(
        """
        SELECT c.*,
               u.full_name AS caller_name,
               u.username AS caller_username
        FROM calls c
        JOIN users u ON u.id = c.caller_id
        WHERE c.receiver_id = ? AND c.status = 'ongoing'
        ORDER BY c.id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def list_history(user_id: int, limit: int = 40) -> list[sqlite3.Row]:
    return get_db().execute(
        """
        SELECT c.*,
               caller.full_name AS caller_name,
               caller.username AS caller_username,
               receiver.full_name AS receiver_name,
               receiver.username AS receiver_username
        FROM calls c
        JOIN users caller ON caller.id = c.caller_id
        JOIN users receiver ON receiver.id = c.receiver_id
        WHERE c.caller_id = ? OR c.receiver_id = ?
        ORDER BY c.created_at DESC, c.id DESC
        LIMIT ?
        """,
        (user_id, user_id, limit),
    ).fetchall()
