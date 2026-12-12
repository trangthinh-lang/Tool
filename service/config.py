"""Runtime configuration shared by the application routers."""

from __future__ import annotations

import os
import time

MAX_BODY_BYTES = 1_000_000
SIGNATURE_TOLERANCE_SECONDS = 300
SERVICE_SLUG = (
    os.environ.get("VIETOPS_TOOL_SLUG", "python-code-converter").strip()
    or "python-code-converter"
)
SERVICE_VERSION = "1.0.0"
STARTED_AT = time.time()


def get_service_slug() -> str:
    return (
        os.environ.get("VIETOPS_TOOL_SLUG", SERVICE_SLUG).strip()
        or "python-code-converter"
    )


def get_configured_secret() -> str | None:
    """Return stripped VietOps shared secret from env, or None if unconfigured."""
    for env_key in (
        "VIETOPS_SHARED_SECRET",
        "SHARED_SECRET",
        "VIETOPS_HMAC_SECRET",
        "HMAC_SECRET",
    ):
        raw = os.environ.get(env_key)
        if raw and raw.strip():
            return raw.strip()
    return None


def is_secret_configured() -> bool:
    return get_configured_secret() is not None


def require_health_signature() -> bool:
    return os.environ.get("REQUIRE_HEALTH_SIGNATURE", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def require_proxy_auth() -> bool:
    return os.environ.get("REQUIRE_PROXY_AUTH", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
