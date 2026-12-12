"""VietOps health-check router (aligned with VietOps NetOps Studio sample)."""

from __future__ import annotations

import time

from service.config import (
    SERVICE_VERSION,
    STARTED_AT,
    get_service_slug,
    is_secret_configured,
    require_health_signature,
)
from service.context import RequestContext
from service.router import Router
from service.security import verify_health_signature

router = Router()


@router.get("/health", alias="health")
async def get_health(ctx: RequestContext) -> None:
    auth_error = (
        verify_health_signature(ctx.headers) if is_secret_configured() else None
    )
    if require_health_signature() and auth_error is not None:
        await ctx.send_json(
            auth_error.status_code,
            {
                "status": "error",
                "summary": auth_error.summary,
                "reason": auth_error.reason,
            },
        )
        return

    signature_verified = is_secret_configured() and auth_error is None
    await ctx.send_json(
        200,
        {
            "status": "healthy",
            "service": get_service_slug(),
            "version": SERVICE_VERSION,
            "uptimeSeconds": int(time.time() - STARTED_AT),
            "capabilities": ["FORM_API", "EMBED_PROXY"],
            "signatureVerified": signature_verified,
        },
        include_metadata=False,
    )
