"""Application configuration loaded from environment variables."""

from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

# Project root — single SQLite file lives at instance/ezn.db
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATABASE_PATH = str(BASE_DIR / "instance" / "ezn.db")

# STUN always available. TURN needs METERED_TURN_API_KEY (free at metered.ca)
# or WEBRTC_ICE_SERVERS JSON override — static openrelay passwords no longer work.
_DEFAULT_ICE_SERVERS: list[dict[str, Any]] = [
    {"urls": "stun:stun.l.google.com:19302"},
    {"urls": "stun:stun1.l.google.com:19302"},
]


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or os.urandom(32).hex()
    BASE_URL = os.environ.get("BASE_URL", "http://localhost:5000").rstrip("/")

    # Session: signed cookie, 7-day absolute lifetime, refreshed on each request
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # Secure cookies when serving over HTTPS (ngrok / production)
    SESSION_COOKIE_SECURE = (
        os.environ.get("SESSION_COOKIE_SECURE", "").lower() in {"1", "true", "yes"}
        or os.environ.get("FLASK_ENV") == "production"
        or BASE_URL.startswith("https://")
    )
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # One database file for the entire app (users, tokens, calls, signals, transactions)
    DATABASE_PATH = os.environ.get("DATABASE_PATH", DEFAULT_DATABASE_PATH)

    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")

    EMAIL_API_URL = os.environ.get(
        "EMAIL_API_URL",
        "https://eznemailsenderapi.pythonanywhere.com/notify",
    )
    EMAIL_API_TOKEN = os.environ.get("EMAIL_API_TOKEN", "ezn-meet-2026")

    # Auth policy
    PASSWORD_MIN_LENGTH = 8
    TOKEN_EXPIRY_MINUTES = 30
    AUTH_RATE_LIMIT_ATTEMPTS = 5
    AUTH_RATE_LIMIT_WINDOW_SECONDS = 15 * 60

    # Profile uploads
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB request ceiling
    AVATAR_MAX_BYTES = 2 * 1024 * 1024
    AVATAR_MAX_EDGE = 512
    AVATAR_ALLOWED_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp"})
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", "static/uploads/avatars")

    # Mock verification OTPs (replace providers for real APIs)
    FAYDA_MOCK_OTP = os.environ.get("FAYDA_MOCK_OTP", "123456")
    TELEBIRR_MOCK_OTP = os.environ.get("TELEBIRR_MOCK_OTP", "123456")

    @property
    def google_oauth_enabled(self) -> bool:
        return bool(self.GOOGLE_CLIENT_ID and self.GOOGLE_CLIENT_SECRET)

    @property
    def webrtc_ice_servers(self) -> list[dict[str, Any]]:
        """Static ICE list from env, or STUN defaults (TURN fetched in webrtc_ice)."""
        raw = (os.environ.get("WEBRTC_ICE_SERVERS") or "").strip()
        if not raw:
            return list(_DEFAULT_ICE_SERVERS)
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and parsed:
                return parsed
        except json.JSONDecodeError:
            pass
        return list(_DEFAULT_ICE_SERVERS)
