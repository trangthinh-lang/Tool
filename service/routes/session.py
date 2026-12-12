"""VietOps Embed Proxy session router."""

from __future__ import annotations

from service.config import require_proxy_auth
from service.context import RequestContext
from service.router import Router
from service.security import extract_proxy_user, verify_proxy_signature

router = Router()

_NO_STORE_HEADERS = ((b"cache-control", b"no-store"),)


@router.get("/session", alias="ui-session")
async def get_session(ctx: RequestContext) -> None:
    user = extract_proxy_user(ctx.headers)
    verified = verify_proxy_signature(ctx.headers)
    if require_proxy_auth() and (not verified or user is None):
        message = (
            "Sign in to VietOps and open this tool through the VietOps portal."
            if ctx.language == "en"
            else "Hãy đăng nhập VietOps và mở công cụ từ cổng VietOps."
        )
        await ctx.send_error(401, message, extra_headers=_NO_STORE_HEADERS)
        return

    resolved_user = user or {
        "id": "guest",
        "email": ctx.header("x-vietops-user-email"),
        "name": "Guest" if ctx.language == "en" else "Khách",
        "role": ctx.header("x-vietops-user-role") or "GUEST",
    }
    await ctx.send_json(
        200,
        {
            "status": "ok",
            "isProxyVerified": verified,
            "authenticated": bool(verified and user is not None),
            "user": resolved_user,
        },
        extra_headers=_NO_STORE_HEADERS,
    )
