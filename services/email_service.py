"""Outbound email via the EZN notify API. Failures never block the UX hard."""

from __future__ import annotations

import logging
from typing import Literal

import requests
from flask import current_app

logger = logging.getLogger(__name__)

EmailType = Literal["verification", "reset"]


def send_auth_email(
    *,
    email: str,
    full_name: str,
    email_type: EmailType,
    link: str,
) -> bool:
    payload = {
        "token": current_app.config["EMAIL_API_TOKEN"],
        "email": email,
        "full_name": full_name,
        "type": email_type,
        "verification_link": link,
    }
    url = current_app.config["EMAIL_API_URL"]

    try:
        response = requests.post(url, json=payload, timeout=12)
        response.raise_for_status()
        data = response.json()
        if not data.get("success"):
            logger.warning("Email API returned non-success: %s", data)
            return False
        return True
    except requests.RequestException as exc:
        logger.error("Email API request failed: %s", exc)
        return False
    except ValueError as exc:
        logger.error("Email API invalid JSON: %s", exc)
        return False
