"""VietOps request signature validation."""

import hashlib
import hmac
import os
import time

from service.config import SERVICE_SLUG, SIGNATURE_TOLERANCE_SECONDS


def is_fresh_timestamp(value: str) -> bool:
    if not value.isascii() or not value.isdecimal() or len(value) > 12:
        return False
    return abs(int(time.time()) - int(value)) <= SIGNATURE_TOLERANCE_SECONDS


def verify_proxy_signature(headers: dict[str, str]) -> bool:
    secret = os.environ.get("VIETOPS_SHARED_SECRET")
    timestamp = headers.get("x-vietops-timestamp", "")
    if (
        not secret
        or headers.get("x-vietops-proxy") != "1"
        or not is_fresh_timestamp(timestamp)
    ):
        return False
    slug = headers.get("x-vietops-tool-slug") or SERVICE_SLUG
    raw_user_id = headers.get("x-vietops-user-id", "")
    user_id = raw_user_id or "guest"
    user_email = headers.get("x-vietops-user-email", "")
    payloads = [f"{timestamp}.{slug}.{user_id}.{user_email}"]
    if not raw_user_id:
        payloads.append(f"{timestamp}.{slug}.guest.")

    signature = headers.get("x-vietops-proxy-signature", "")
    for payload in payloads:
        expected = (
            "sha256="
            + hmac.new(
                secret.encode("utf-8"),
                payload.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
        )
        if hmac.compare_digest(signature, expected):
            return True
    return False
