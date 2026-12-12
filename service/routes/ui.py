"""Web UI page router serving the CodeMirror converter interface."""

from __future__ import annotations

from service.context import RequestContext
from service.router import Router
from service.templates.ui import ui_html

router = Router()

_UI_SECURITY_HEADERS = (
    (
        b"content-security-policy",
        b"default-src 'none'; script-src 'unsafe-inline' https://cdnjs.cloudflare.com; style-src 'unsafe-inline' https://cdnjs.cloudflare.com; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self' https://vietops.com",
    ),
    (b"x-content-type-options", b"nosniff"),
)


@router.get("/", alias="ui")
@router.get("/ui", alias="ui")
@router.get("/ui/", alias="ui")
async def render_ui_page(ctx: RequestContext) -> None:
    await ctx.send_html(ui_html(ctx.language), extra_headers=_UI_SECURITY_HEADERS)


@router.get("/favicon.ico", alias="favicon")
async def favicon(ctx: RequestContext) -> None:
    await ctx.send(
        {
            "type": "http.response.start",
            "status": 204,
            "headers": [
                (b"server", b"VIETOPS Server"),
                (b"x-powered-by", b"ASP.NET"),
                (b"cache-control", b"public, max-age=86400"),
            ],
        }
    )
    await ctx.send({"type": "http.response.body", "body": b""})


__all__ = ["router", "ui_html"]
