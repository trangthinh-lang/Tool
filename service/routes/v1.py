"""VietOps external API v1 router (HMAC-signed)."""

from __future__ import annotations

from service.context import RequestContext
from service.router import Router
from service.security import require_shared_secret, verify_execute_signature
from service.services.conversion import execute_conversion

router = Router(prefix="/v1")


@router.post("/execute", alias="execute")
async def execute_code_conversion(ctx: RequestContext) -> None:
    _, config_error = require_shared_secret()
    if config_error is not None:
        await ctx.send_json(
            config_error.status_code,
            {
                "status": "error",
                "summary": config_error.summary,
                "reason": config_error.reason,
            },
        )
        return

    raw_body = await ctx.read_raw_body()
    if raw_body is None:
        return

    auth_error = verify_execute_signature(ctx.headers, raw_body)
    if auth_error is not None:
        await ctx.send_json(
            auth_error.status_code,
            {
                "status": "error",
                "summary": auth_error.summary,
                "reason": auth_error.reason,
            },
        )
        return

    request_data = await ctx.parse_json(raw_body)
    if request_data is None:
        return

    ctx.update_from_payload(request_data)
    status_code, payload = execute_conversion(request_data)
    await ctx.send_json(status_code, payload)
