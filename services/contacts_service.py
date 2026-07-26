"""User discovery — search and paginated contact listing."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from db import get_db

PAGE_SIZE = 12
MAX_QUERY_LEN = 64
# Escape LIKE wildcards so user input is treated literally, then wrap with %
_LIKE_ESCAPE = re.compile(r"([\\%_])")


@dataclass(frozen=True)
class ContactPage:
    users: list[sqlite3.Row]
    page: int
    page_size: int
    total: int
    query: str

    @property
    def total_pages(self) -> int:
        if self.total == 0:
            return 1
        return max(1, (self.total + self.page_size - 1) // self.page_size)

    @property
    def has_prev(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.total_pages


def _sanitize_query(raw: str | None) -> str:
    q = (raw or "").strip()
    if len(q) > MAX_QUERY_LEN:
        q = q[:MAX_QUERY_LEN]
    return q


def _like_pattern(query: str) -> str:
    escaped = _LIKE_ESCAPE.sub(r"\\\1", query)
    return f"%{escaped}%"


def search_contacts(
    *,
    viewer_id: int,
    query: str | None = None,
    page: int = 1,
    page_size: int = PAGE_SIZE,
) -> ContactPage:
    """
    List discoverable users (email-verified), excluding the viewer.
    Search matches username, email, or full name (case-insensitive substring).
    """
    q = _sanitize_query(query)
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or PAGE_SIZE), 50))
    offset = (page - 1) * page_size

    db = get_db()
    params: list[object] = [viewer_id]
    where = "id != ?"

    if q:
        where += """
            AND (
                username LIKE ? ESCAPE '\\'
                OR email LIKE ? ESCAPE '\\'
                OR full_name LIKE ? ESCAPE '\\'
            )
        """
        pattern = _like_pattern(q)
        params.extend([pattern, pattern, pattern])

    total_row = db.execute(
        f"SELECT COUNT(*) AS c FROM users WHERE {where}",
        params,
    ).fetchone()
    total = int(total_row["c"]) if total_row else 0

    rows = db.execute(
        f"""
        SELECT id, full_name, username, email, profile_pic,
               fayda_verified, telebirr_verified, bio
        FROM users
        WHERE {where}
        ORDER BY full_name COLLATE NOCASE ASC, id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return ContactPage(
        users=list(rows),
        page=page,
        page_size=page_size,
        total=total,
        query=q,
    )


def get_contact(user_id: int, *, viewer_id: int) -> sqlite3.Row | None:
    """Fetch a single callable contact (verified, not self)."""
    return get_db().execute(
        """
        SELECT id, full_name, username, email, profile_pic,
               fayda_verified, telebirr_verified, bio
        FROM users
        WHERE id = ? AND id != ?
        """,
        (user_id, viewer_id),
    ).fetchone()
