"""SQLite access layer — schema is PostgreSQL-ready (standard SQL types)."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from flask import current_app, g
from werkzeug.security import generate_password_hash

# Demo accounts for hackathon demos.
# Default password for all seed users: password123
SEED_USERS = [
    {
        "full_name": "Haileab Mulugeta",
        "username": "haileab",
        "email": "haileab@ezn.com",
        "bio": "Frontend engineer — EZN",
        "role": "hearing",
    },
    {
        "full_name": "Kaleab Mekasha",
        "username": "kaleab",
        "email": "kaleab@ezn.com",
        "bio": "Lead — EZN",
        # Hearing / listener — speech→avatar in calls
        "role": "hearing",
    },
    {
        "full_name": "Natnael Mequanent",
        "username": "natnael",
        "email": "natnael@ezn.com",
        "bio": "Mobile engineer — EZN",
        "role": "hearing",
    },
    {
        "full_name": "Yohannes",
        "username": "yohannes",
        "email": "yohannes@ezn.com",
        "bio": "AI/ML engineer — EZN",
        # Deaf — sign→speech (hands) in calls
        "role": "deaf",
    },
]

SCHEMA_SQL = """
-- Users: platform participants
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    username TEXT UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL DEFAULT '',
    google_id TEXT UNIQUE,
    profile_pic TEXT,
    phone_number TEXT,
    bio TEXT,
    role TEXT CHECK (role IS NULL OR role IN ('deaf', 'hearing')),
    email_verified INTEGER NOT NULL DEFAULT 0 CHECK (email_verified IN (0, 1)),
    fayda_verified INTEGER NOT NULL DEFAULT 0 CHECK (fayda_verified IN (0, 1)),
    fayda_id TEXT,
    telebirr_verified INTEGER NOT NULL DEFAULT 0 CHECK (telebirr_verified IN (0, 1)),
    telebirr_phone TEXT,
    subscription_plan TEXT,
    remaining_minutes INTEGER NOT NULL DEFAULT 0,
    subscription_expires_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_google_id ON users(google_id);

-- Auth tokens: email verification + password reset (hashed at rest)
CREATE TABLE IF NOT EXISTS auth_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    purpose TEXT NOT NULL CHECK (purpose IN ('verification', 'reset')),
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_auth_tokens_hash ON auth_tokens(token_hash);
CREATE INDEX IF NOT EXISTS idx_auth_tokens_user ON auth_tokens(user_id);

-- Calls: WebRTC communication sessions
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caller_id INTEGER NOT NULL REFERENCES users(id),
    receiver_id INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL DEFAULT 'ongoing'
        CHECK (status IN ('ongoing', 'completed', 'missed', 'failed')),
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    connected_at TEXT,
    ended_at TEXT,
    duration_minutes INTEGER NOT NULL DEFAULT 0,
    minutes_deducted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_calls_caller ON calls(caller_id);
CREATE INDEX IF NOT EXISTS idx_calls_receiver ON calls(receiver_id);
CREATE INDEX IF NOT EXISTS idx_calls_status ON calls(status);

-- WebRTC signaling messages (offer / answer / ICE / hangup)
CREATE TABLE IF NOT EXISTS call_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id INTEGER NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
    sender_id INTEGER NOT NULL REFERENCES users(id),
    signal_type TEXT NOT NULL
        CHECK (signal_type IN ('offer', 'answer', 'ice', 'hangup', 'caption', 'avatar')),
    payload TEXT NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0 CHECK (consumed IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_call_signals_poll
    ON call_signals(call_id, consumed, id);

-- Transactions: financial + minute activity (schema ready for Feature 5)
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    type TEXT NOT NULL CHECK (type IN ('subscription', 'deposit', 'withdrawal', 'usage')),
    amount REAL NOT NULL DEFAULT 0,
    minutes INTEGER NOT NULL DEFAULT 0,
    description TEXT,
    reference TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'completed', 'failed')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_transactions_user ON transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_transactions_reference ON transactions(reference);
"""


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        path = current_app.config["DATABASE_PATH"]
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_: Any = None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@contextmanager
def db_cursor() -> Iterator[sqlite3.Cursor]:
    conn = get_db()
    cur = conn.cursor()
    try:
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db() -> None:
    conn = get_db()
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    _migrate_users_table(conn)
    _migrate_calls_table(conn)
    _migrate_call_signals_table(conn)
    _seed_demo_users(conn)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {row["name"] for row in rows}


def _migrate_users_table(conn: sqlite3.Connection) -> None:
    """Add columns introduced after the initial scaffold without wiping data."""
    columns = _table_columns(conn, "users")
    additions = [
        ("email_verified", "INTEGER NOT NULL DEFAULT 0"),
        ("fayda_verified", "INTEGER NOT NULL DEFAULT 0"),
        ("fayda_id", "TEXT"),
        ("telebirr_verified", "INTEGER NOT NULL DEFAULT 0"),
        ("telebirr_phone", "TEXT"),
        ("subscription_plan", "TEXT"),
        ("remaining_minutes", "INTEGER NOT NULL DEFAULT 0"),
        ("subscription_expires_at", "TEXT"),
        ("role", "TEXT"),
    ]
    for name, definition in additions:
        if name not in columns:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
    # Signup email verification is disabled — unlock any legacy unverified accounts.
    conn.execute("UPDATE users SET email_verified = 1 WHERE email_verified = 0")
    conn.commit()


def _migrate_calls_table(conn: sqlite3.Connection) -> None:
    if "calls" not in {
        r["name"]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }:
        return
    columns = _table_columns(conn, "calls")
    if "connected_at" not in columns:
        conn.execute("ALTER TABLE calls ADD COLUMN connected_at TEXT")
    conn.commit()


def _migrate_call_signals_table(conn: sqlite3.Connection) -> None:
    """Widen signal_type CHECK so caption + avatar signaling works."""
    tables = {
        r["name"]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "call_signals" not in tables:
        return

    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='call_signals'"
    ).fetchone()
    create_sql = (sql["sql"] if sql else "") or ""
    if "'caption'" in create_sql and "'avatar'" in create_sql:
        return

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS call_signals_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            call_id INTEGER NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
            sender_id INTEGER NOT NULL REFERENCES users(id),
            signal_type TEXT NOT NULL
                CHECK (signal_type IN ('offer', 'answer', 'ice', 'hangup', 'caption', 'avatar')),
            payload TEXT NOT NULL,
            consumed INTEGER NOT NULL DEFAULT 0 CHECK (consumed IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO call_signals_new (
            id, call_id, sender_id, signal_type, payload, consumed, created_at
        )
        SELECT id, call_id, sender_id, signal_type, payload, consumed, created_at
        FROM call_signals
        WHERE signal_type IN ('offer', 'answer', 'ice', 'hangup', 'caption', 'avatar');
        DROP TABLE call_signals;
        ALTER TABLE call_signals_new RENAME TO call_signals;
        CREATE INDEX IF NOT EXISTS idx_call_signals_poll
            ON call_signals(call_id, consumed, id);
        """
    )
    conn.commit()


def _seed_demo_users(conn: sqlite3.Connection) -> None:
    # Seed password documented only in comments / seed code: password123
    password_hash = generate_password_hash("password123")
    for user in SEED_USERS:
        existing = conn.execute(
            "SELECT id, password_hash FROM users WHERE email = ?",
            (user["email"],),
        ).fetchone()
        if existing:
            # Keep demo accounts usable after schema/hash upgrades
            needs_rehash = not str(existing["password_hash"] or "").startswith(
                ("pbkdf2:", "scrypt:")
            )
            conn.execute(
                """
                UPDATE users
                SET email_verified = 1,
                    username = COALESCE(username, ?),
                    bio = COALESCE(bio, ?),
                    role = ?,
                    fayda_verified = 1,
                    telebirr_verified = 1,
                    remaining_minutes = CASE
                        WHEN remaining_minutes IS NULL OR remaining_minutes < 30
                        THEN 120 ELSE remaining_minutes END,
                    password_hash = CASE WHEN ? THEN ? ELSE password_hash END,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    user["username"],
                    user["bio"],
                    user.get("role"),
                    1 if needs_rehash else 0,
                    password_hash,
                    existing["id"],
                ),
            )
            continue
        conn.execute(
            """
            INSERT INTO users (
                full_name, email, username, password_hash,
                email_verified, bio, role,
                fayda_verified, telebirr_verified, remaining_minutes
            ) VALUES (?, ?, ?, ?, 1, ?, ?, 1, 1, 120)
            """,
            (
                user["full_name"],
                user["email"],
                user["username"],
                password_hash,
                user["bio"],
                user.get("role"),
            ),
        )
    conn.commit()
