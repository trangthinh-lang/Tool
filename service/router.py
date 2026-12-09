"""ASGI router that dispatches public paths to route handlers."""

from typing import Any, NamedTuple
from urllib.parse import parse_qs

from service.http import language_for, request_id_for, send_json
from service.routes import conversion, health, session, ui


class Route(NamedTuple):
    name: str
    method: str


PATH_ROUTES = {
    "/health": Route("health", "GET"),
    "/v1/execute": Route("execute", "POST"),
    "/ui": Route("ui", "GET"),
    "/ui/": Route("ui", "GET"),
    "/ui/api/convert": Route("ui-convert", "POST"),
    "/ui/api/format": Route("ui-format", "POST"),
    "/ui/api/session": Route("ui-session", "GET"),
}
ROUTE_NAMES = {route.name for route in PATH_ROUTES.values()}
ROUTES_BY_NAME = {route.name: route for route in PATH_ROUTES.values()}


async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
    if scope["type"] != "http":
        return

    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    language = language_for(headers)
    request_id = request_id_for(headers, {})
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    requested_route = query.get("route", [""])[0]
    route_name = (
        requested_route
        if requested_route in ROUTE_NAMES
        else PATH_ROUTES.get(scope.get("path", ""), Route("", "")).name
    )
    method = scope.get("method", "")

    if route_name == "ui" and method == "GET":
        await ui.handle(send, language)
        return
    if route_name == "health" and method == "GET":
        await health.handle(send, headers, language, request_id)
        return
    if route_name == "ui-session" and method == "GET":
        await session.handle(send, headers, language, request_id)
        return
    if route_name == "execute" and method == "POST":
        await conversion.handle_execute(send, receive, headers, request_id, language)
        return
    if route_name in ("ui-convert", "ui-format") and method == "POST":
        await conversion.handle_embed(
            send,
            receive,
            headers,
            request_id,
            language,
            action="format" if route_name == "ui-format" else "convert",
        )
        return

    if not route_name:
        await send_json(
            send,
            404,
            {"status": "error", "summary": "Không tìm thấy endpoint."},
            language,
            request_id,
        )
        return

    allowed_method = ROUTES_BY_NAME[route_name].method.encode("ascii")
    await send_json(
        send,
        405,
        {"status": "error", "summary": "HTTP method không được hỗ trợ."},
        language,
        request_id,
        extra_headers=((b"allow", allowed_method),),
    )
