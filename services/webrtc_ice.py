"""Resolve ICE servers for WebRTC (STUN + optional TURN)."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

import requests

from config import Config

logger = logging.getLogger(__name__)

_cache: dict[str, Any] = {"at": 0.0, "servers": None}
_CACHE_TTL = 4 * 60  # Metered creds are short-lived; refresh every few minutes


def get_ice_servers() -> list[dict[str, Any]]:
    """
    Return iceServers for RTCPeerConnection.

    Priority:
      1. WEBRTC_ICE_SERVERS JSON env
      2. Metered TURN API (METERED_TURN_API_KEY + optional METERED_DOMAIN)
      3. STUN-only fallback
    """
    cfg = Config()
    custom = cfg.webrtc_ice_servers
    # If user set WEBRTC_ICE_SERVERS explicitly (not just defaults), use it.
    raw = (os.environ.get("WEBRTC_ICE_SERVERS") or "").strip()
    if raw:
        return custom

    api_key = (os.environ.get("METERED_TURN_API_KEY") or "").strip()
    if not api_key:
        return list(custom)

    now = time.time()
    if _cache["servers"] and now - float(_cache["at"]) < _CACHE_TTL:
        return list(_cache["servers"])

    domain = (os.environ.get("METERED_DOMAIN") or "").strip().rstrip("/")
    if domain.startswith("https://"):
        domain = domain[len("https://") :]
    if not domain:
        domain = "openrelay.metered.ca"

    url = f"https://{domain}/api/v1/turn/credentials?apiKey={api_key}"
    try:
        res = requests.get(url, timeout=6)
        res.raise_for_status()
        data = res.json()
        servers: list[dict[str, Any]]
        if isinstance(data, list):
            servers = data
        elif isinstance(data, dict) and isinstance(data.get("iceServers"), list):
            servers = data["iceServers"]
        else:
            logger.warning("Unexpected Metered TURN response: %s", data)
            return list(custom)

        # Always keep Google STUN in front
        merged = list(custom)
        for item in servers:
            if item not in merged:
                merged.append(item)
        _cache["at"] = now
        _cache["servers"] = merged
        return list(merged)
    except (requests.RequestException, json.JSONDecodeError, ValueError) as exc:
        logger.warning("Metered TURN fetch failed: %s", exc)
        if _cache["servers"]:
            return list(_cache["servers"])
        return list(custom)


def has_turn(servers: list[dict[str, Any]] | None = None) -> bool:
    servers = servers if servers is not None else get_ice_servers()
    for entry in servers:
        urls = entry.get("urls")
        if isinstance(urls, str):
            urls = [urls]
        for u in urls or []:
            if str(u).lower().startswith("turn"):
                return True
    return False
