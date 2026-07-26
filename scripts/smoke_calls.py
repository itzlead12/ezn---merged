"""Smoke test for Feature 7 — WebRTC calling lifecycle (signaling + billing)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from _db_helpers import make_temp_database  # noqa: E402


def csrf_from(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "CSRF missing"
    return match.group(1)


def login(client, email: str) -> None:
    page = client.get("/login")
    csrf = csrf_from(page.get_data(as_text=True))
    response = client.post(
        "/login",
        data={"csrf_token": csrf, "email": email, "password": "password123"},
        follow_redirects=False,
    )
    assert response.status_code == 302


def verify_and_subscribe(client, fayda_id: str, phone: str) -> None:
    page = client.get("/verify/fayda")
    csrf = csrf_from(page.get_data(as_text=True))
    client.post(
        "/verify/fayda",
        data={"csrf_token": csrf, "step": "start", "fayda_id": fayda_id},
    )
    page = client.get("/verify/fayda")
    csrf = csrf_from(page.get_data(as_text=True))
    client.post(
        "/verify/fayda",
        data={"csrf_token": csrf, "step": "confirm", "otp": "123456"},
    )

    page = client.get("/verify/telebirr")
    csrf = csrf_from(page.get_data(as_text=True))
    client.post(
        "/verify/telebirr",
        data={"csrf_token": csrf, "step": "start", "telebirr_phone": phone},
    )
    page = client.get("/verify/telebirr")
    csrf = csrf_from(page.get_data(as_text=True))
    client.post(
        "/verify/telebirr",
        data={"csrf_token": csrf, "step": "confirm", "otp": "123456"},
    )

    confirm = client.get("/packages/daily/confirm")
    csrf = csrf_from(confirm.get_data(as_text=True))
    client.post(
        "/packages/daily/buy",
        data={"csrf_token": csrf, "confirm": "1"},
    )


def main() -> None:
    db_path = make_temp_database()

    app = create_app()
    app.config["DATABASE_PATH"] = str(db_path)
    app.config["TESTING"] = True

    with app.app_context():
        from db import init_db

        init_db()

    caller = app.test_client()
    callee = app.test_client()

    login(caller, "haileab@ezn.com")
    verify_and_subscribe(caller, "811122233344", "0911111111")

    login(callee, "kaleab@ezn.com")
    # Callee only needs email verified to join; no package required

    with app.app_context():
        from services import auth_service

        kaleab = auth_service.get_user_by_email("kaleab@ezn.com")
        haileab = auth_service.get_user_by_email("haileab@ezn.com")
        assert kaleab and haileab
        assert haileab["remaining_minutes"] == 10
        kaleab_id = kaleab["id"]
        haileab_id = haileab["id"]

    confirm = caller.get(f"/call/{kaleab_id}")
    assert confirm.status_code == 200
    csrf = csrf_from(confirm.get_data(as_text=True))
    start = caller.post(
        f"/call/{kaleab_id}",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert start.status_code == 302
    assert "/call/room/" in start.headers["Location"]
    call_id = int(start.headers["Location"].rstrip("/").split("/")[-1])

    room = caller.get(f"/call/room/{call_id}")
    assert room.status_code == 200
    assert b"webrtc-call.js" in room.data

    # Incoming banner API for callee
    incoming = callee.get("/api/calls/incoming")
    assert incoming.status_code == 200
    payload = incoming.get_json()
    assert payload["call"]["id"] == call_id

    # Signaling exchange
    offer = {"type": "offer", "sdp": "v=0-fake"}
    res = caller.post(
        f"/api/calls/{call_id}/signal",
        json={"type": "offer", "payload": offer},
    )
    assert res.get_json()["ok"] is True

    polled = callee.get(f"/api/calls/{call_id}/signal").get_json()
    assert polled["ok"] is True
    assert len(polled["signals"]) == 1
    assert polled["signals"][0]["type"] == "offer"

    answer = {"type": "answer", "sdp": "v=0-answer"}
    callee.post(
        f"/api/calls/{call_id}/signal",
        json={"type": "answer", "payload": answer},
    )
    polled = caller.get(f"/api/calls/{call_id}/signal").get_json()
    assert any(s["type"] == "answer" for s in polled["signals"])

    assert caller.post(f"/api/calls/{call_id}/connected").get_json()["ok"] is True

    # Force connected_at into the past so billing rounds up to >= 1 minute
    with app.app_context():
        from db import get_db

        get_db().execute(
            "UPDATE calls SET connected_at = datetime('now', '-90 seconds') WHERE id = ?",
            (call_id,),
        )
        get_db().commit()

    end = caller.post(f"/api/calls/{call_id}/end", json={"reason": "completed"})
    body = end.get_json()
    assert body["ok"] is True
    assert body["summary"]["status"] == "completed"
    assert body["summary"]["duration_minutes"] == 2  # ceil(90/60)
    assert body["summary"]["minutes_deducted"] == 2

    with app.app_context():
        from services import auth_service

        haileab = auth_service.get_user_by_email("haileab@ezn.com")
        assert haileab["remaining_minutes"] == 8

    history = caller.get("/calls")
    assert history.status_code == 200
    assert b"completed" in history.data

    print("ALL CALLS SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
