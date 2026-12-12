"""VietOps health-check router."""

from __future__ import annotations

import time

from service.config import (
    SERVICE_VERSION,
    STARTED_AT,
    allow_public_health,
    get_service_slug,
    is_secret_configured,
)
from service.context import RequestContext
from service.router import Router
from service.security import verify_health_signature

router = Router()


@router.get("/health", alias="health")
async def get_health(ctx: RequestContext) -> None:
    secret_configured = is_secret_configured()
    must_verify = secret_configured and not allow_public_health()
    if must_verify:
        auth_error = verify_health_signature(ctx.headers)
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

    await ctx.send_json(
        200,
        {
            "status": "healthy",
            "service": get_service_slug(),
            "version": SERVICE_VERSION,
            "uptimeSeconds": int(time.time() - STARTED_AT),
            "capabilities": ["FORM_API", "EMBED_PROXY"],
            "signatureVerified": must_verify,
        },
        include_metadata=False,
    )
