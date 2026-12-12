"""Authenticated VietOps Embed Proxy session router."""

from __future__ import annotations

from service.context import RequestContext
from service.router import Router
from service.security import extract_proxy_user, verify_proxy_signature

router = Router()

_NO_STORE_HEADERS = ((b"cache-control", b"no-store"),)


@router.get("/session", alias="ui-session")
async def get_session(ctx: RequestContext) -> None:
    user = extract_proxy_user(ctx.headers)
    if not verify_proxy_signature(ctx.headers) or user is None:
        message = (
            "Sign in to VietOps and open this tool through the VietOps portal."
            if ctx.language == "en"
            else "Hãy đăng nhập VietOps và mở công cụ từ cổng VietOps."
        )
        await ctx.send_error(401, message, extra_headers=_NO_STORE_HEADERS)
        return

    await ctx.send_json(
        200,
        {"status": "ok", "user": user},
        extra_headers=_NO_STORE_HEADERS,
    )
