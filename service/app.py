"""ASGI application factory that wires all domain routers."""

from __future__ import annotations

from service.router import ASGIApplication
from service.routes import (
    health_router,
    root_api_router,
    ui_api_router,
    ui_router,
    v1_router,
)


def create_app() -> ASGIApplication:
    """Create and configure the ASGI application with all domain routers."""
    application = ASGIApplication()

    # Operational health endpoint: GET /health
    application.include_router(health_router)

    # VietOps external API v1 (HMAC-signed): POST /v1/execute
    application.include_router(v1_router)

    # Server-rendered Web UI pages: GET /, /ui, /ui/, /favicon.ico
    application.include_router(ui_router)

    # Embedded UI API (VietOps Embed Proxy): /ui/api/* and mirrored /api/*
    application.include_router(ui_api_router)
    application.include_router(root_api_router)

    return application


app = create_app()
