"""VietOps health-check endpoint."""

import hashlib
import hmac
import os
import time
from typing import Any

from service.config import SERVICE_SLUG, SERVICE_VERSION, STARTED_AT
from service.http import send_json
from service.security import is_fresh_timestamp


async def handle(
    send: Any, headers: dict[str, str], language: str, request_id: str
) -> None:
    secret = os.environ.get("VIETOPS_SHARED_SECRET")
    if not secret:
        await send_json(
            send,
            503,
            {"status": "error", "summary": "Thiếu cấu hình VIETOPS_SHARED_SECRET."},
            language,
            request_id,
        )
        return
    timestamp = headers.get("x-vietops-timestamp", "")
    signature = headers.get("x-vietops-signature", "")
    expected = (
        "sha256="
        + hmac.new(
            secret.encode("utf-8"),
            f"{timestamp}.health".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
    )
    if (
        headers.get("x-vietops-health-check") != "1"
        or not is_fresh_timestamp(timestamp)
        or not hmac.compare_digest(signature, expected)
    ):
        await send_json(
            send,
            401,
            {"status": "error", "summary": "Chữ ký health check không hợp lệ."},
            language,
            request_id,
        )
        return
    await send_json(
        send,
        200,
        {
            "status": "healthy",
            "service": SERVICE_SLUG,
            "version": SERVICE_VERSION,
            "uptimeSeconds": int(time.time() - STARTED_AT),
            "capabilities": ["FORM_API", "EMBED_PROXY"],
        },
        language,
        request_id,
        include_metadata=False,
    )
