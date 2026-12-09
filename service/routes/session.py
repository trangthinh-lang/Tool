"""Authenticated VietOps Embed Proxy session endpoint."""

from typing import Any
from urllib.parse import unquote

from service.http import send_json
from service.security import verify_proxy_signature


async def handle(
    send: Any, headers: dict[str, str], language: str, request_id: str
) -> None:
    user_id = headers.get("x-vietops-user-id", "")
    if not verify_proxy_signature(headers) or not user_id:
        message = (
            "Sign in to VietOps and open this tool through the VietOps portal."
            if language == "en"
            else "Hãy đăng nhập VietOps và mở công cụ từ cổng VietOps."
        )
        await send_json(
            send,
            401,
            {"status": "error", "summary": message},
            language,
            request_id,
            extra_headers=((b"cache-control", b"no-store"),),
        )
        return
    await send_json(
        send,
        200,
        {
            "status": "ok",
            "user": {
                "id": user_id,
                "email": headers.get("x-vietops-user-email", ""),
                "name": unquote(headers.get("x-vietops-user-name", "")),
                "role": headers.get("x-vietops-user-role", ""),
            },
        },
        language,
        request_id,
        extra_headers=((b"cache-control", b"no-store"),),
    )
