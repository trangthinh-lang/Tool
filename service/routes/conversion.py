"""VietOps Embed Proxy UI API router for code conversion and formatting."""

from __future__ import annotations

from typing import Any

from service.config import require_proxy_auth
from service.context import RequestContext
from service.http import send_json
from service.router import RouteHandler, Router
from service.security import verify_proxy_signature
from service.services.conversion import execute_conversion, execute_format

router = Router()


async def _require_proxy_auth(
    ctx: RequestContext, call_next: RouteHandler
) -> None:
    if require_proxy_auth() and not verify_proxy_signature(ctx.headers):
        await ctx.send_error(
            401, "Yêu cầu giao diện phải đi qua VietOps Embed Proxy."
        )
        return
    await call_next(ctx)


router.add_middleware(_require_proxy_auth)


@router.post("/convert", alias="ui-convert")
async def convert_via_ui(ctx: RequestContext) -> None:
    request_data = await ctx.read_json()
    if request_data is None:
        return
    ctx.update_from_payload(request_data)
    status_code, payload = execute_conversion(request_data)
    await ctx.send_json(status_code, payload)


@router.post("/format", alias="ui-format")
async def format_via_ui(ctx: RequestContext) -> None:
    request_data = await ctx.read_json()
    if request_data is None:
        return
    ctx.update_from_payload(request_data)
    status_code, payload = execute_format(request_data, ctx.language)
    await ctx.send_json(status_code, payload)


async def convert_and_respond(
    send: Any,
    request_data: dict[str, Any],
    request_id: str,
    language: str,
) -> None:
    """Backward-compatible helper for direct conversion responses."""
    status_code, payload = execute_conversion(request_data)
    await send_json(send, status_code, payload, language, request_id)


async def format_and_respond(
    send: Any,
    request_data: dict[str, Any],
    request_id: str,
    language: str,
) -> None:
    """Backward-compatible helper for direct formatting responses."""
    status_code, payload = execute_format(request_data, language)
    await send_json(send, status_code, payload, language, request_id)
