"""Centralized VietOps HMAC and Embed Proxy signature validation."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import NamedTuple
from urllib.parse import unquote

from service.config import (
    SIGNATURE_TOLERANCE_SECONDS,
    get_configured_secret,
    get_service_slug,
)


class AuthError(NamedTuple):
    """Structured authentication or configuration error with diagnostic reason."""

    status_code: int
    summary: str
    reason: str


def get_shared_secret() -> str | None:
    return get_configured_secret()


def require_shared_secret() -> tuple[str | None, AuthError | None]:
    secret = get_shared_secret()
    if not secret:
        return None, AuthError(
            503,
            "Thiếu cấu hình VIETOPS_SHARED_SECRET.",
            "missing_shared_secret",
        )
    return secret, None


def is_fresh_timestamp(value: str) -> bool:
    """Validate unix timestamp in seconds (<=11 digits) or milliseconds (12-14 digits)."""
    cleaned = value.strip()
    if not cleaned or not cleaned.isascii() or not cleaned.isdecimal():
        return False
    if len(cleaned) <= 11:
        ts_seconds = int(cleaned)
    elif len(cleaned) <= 14:
        ts_seconds = int(cleaned) / 1000.0
    else:
        return False
    return abs(time.time() - ts_seconds) <= SIGNATURE_TOLERANCE_SECONDS


def sign_hmac_sha256(secret: str, payload: bytes) -> str:
    digest = hmac.new(
        secret.strip().encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"


def verify_health_signature(headers: dict[str, str]) -> AuthError | None:
    secret, config_error = require_shared_secret()
    if config_error is not None or secret is None:
        return config_error

    health_flag = headers.get("x-vietops-health-check", "").strip().lower()
    if health_flag and health_flag not in ("1", "true"):
        return AuthError(
            401,
            "Chữ ký health check không hợp lệ.",
            "invalid_health_check_header",
        )
    timestamp = headers.get("x-vietops-timestamp", "").strip()
    if not is_fresh_timestamp(timestamp):
        return AuthError(
            401,
            "Chữ ký health check không hợp lệ.",
            "stale_or_invalid_timestamp",
        )
    signature = headers.get("x-vietops-signature", "").strip().lower()
    if not signature:
        return AuthError(
            401,
            "Chữ ký health check không hợp lệ.",
            "missing_signature",
        )
    # Primary spec payload: "<timestamp>.health" (plus empty-body fallback "<timestamp>.")
    for payload in (f"{timestamp}.health", f"{timestamp}."):
        expected = sign_hmac_sha256(secret, payload.encode("utf-8"))
        if hmac.compare_digest(signature, expected):
            return None
    return AuthError(
        401,
        "Chữ ký health check không hợp lệ.",
        "signature_mismatch",
    )


def verify_execute_signature(
    headers: dict[str, str], raw_body: bytes
) -> AuthError | None:
    secret, config_error = require_shared_secret()
    if config_error is not None or secret is None:
        return config_error

    timestamp = headers.get("x-vietops-timestamp", "").strip()
    if not is_fresh_timestamp(timestamp):
        return AuthError(
            401,
            "Chữ ký request không hợp lệ.",
            "stale_or_invalid_timestamp",
        )
    signature = headers.get("x-vietops-signature", "").strip().lower()
    if not signature:
        return AuthError(
            401,
            "Chữ ký request không hợp lệ.",
            "missing_signature",
        )
    payload = timestamp.encode("ascii", errors="ignore") + b"." + raw_body
    expected = sign_hmac_sha256(secret, payload)
    if not hmac.compare_digest(signature, expected):
        return AuthError(
            401,
            "Chữ ký request không hợp lệ.",
            "signature_mismatch",
        )
    return None


def verify_proxy_signature(headers: dict[str, str]) -> bool:
    secret = get_shared_secret()
    timestamp = headers.get("x-vietops-timestamp", "").strip()
    proxy_flag = headers.get("x-vietops-proxy", "").strip()
    if (
        not secret
        or (proxy_flag and proxy_flag != "1")
        or not is_fresh_timestamp(timestamp)
    ):
        return False

    slug = headers.get("x-vietops-tool-slug", "").strip() or get_service_slug()
    raw_user_id = headers.get("x-vietops-user-id", "").strip()
    user_id = raw_user_id or "guest"
    user_email = headers.get("x-vietops-user-email", "").strip()
    payloads = [f"{timestamp}.{slug}.{user_id}.{user_email}"]
    if not raw_user_id:
        payloads.append(f"{timestamp}.{slug}.guest.")

    signature = headers.get("x-vietops-proxy-signature", "").strip().lower()
    if not signature:
        return False
    for payload in payloads:
        expected = sign_hmac_sha256(secret, payload.encode("utf-8"))
        if hmac.compare_digest(signature, expected):
            return True
    return False


def extract_proxy_user(headers: dict[str, str]) -> dict[str, str] | None:
    user_id = headers.get("x-vietops-user-id", "").strip()
    if not user_id:
        return None
    return {
        "id": user_id,
        "email": headers.get("x-vietops-user-email", "").strip(),
        "name": unquote(headers.get("x-vietops-user-name", "").strip()),
        "role": headers.get("x-vietops-user-role", "").strip(),
    }
