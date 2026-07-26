"""Simple in-memory rate limiter for auth endpoints (single-process demo)."""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock

_lock = Lock()
_attempts: dict[str, list[float]] = defaultdict(list)


def is_rate_limited(key: str, max_attempts: int, window_seconds: int) -> bool:
    now = time.time()
    cutoff = now - window_seconds
    with _lock:
        stamps = [t for t in _attempts[key] if t >= cutoff]
        _attempts[key] = stamps
        return len(stamps) >= max_attempts


def record_attempt(key: str) -> None:
    with _lock:
        _attempts[key].append(time.time())


def clear_attempts(key: str) -> None:
    with _lock:
        _attempts.pop(key, None)
