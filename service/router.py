"""Composable ASGI router supporting prefixes, middlewares, and Vercel aliases."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from service.context import RequestContext

RouteHandler = Callable[[RequestContext], Awaitable[None]]
Middleware = Callable[[RequestContext, RouteHandler], Awaitable[None]]


def _join_paths(prefix: str, path: str) -> str:
    if not prefix:
        return path or "/"
    clean_prefix = "/" + prefix.strip("/")
    if not path:
        return clean_prefix
    if path == "/":
        return clean_prefix + "/"
    return clean_prefix + "/" + path.lstrip("/")


@dataclass(frozen=True)
class Route:
    """Single HTTP route binding."""

    method: str
    path: str
    handler: RouteHandler
    alias: str | None = None
    middlewares: tuple[Middleware, ...] = ()


class Router:
    """Groups related routes under an optional URL prefix and middleware chain."""

    def __init__(
        self,
        prefix: str = "",
        *,
        middlewares: Sequence[Middleware] = (),
    ) -> None:
        self.prefix = prefix
        self._middlewares: list[Middleware] = list(middlewares)
        self._routes: list[Route] = []

    def add_middleware(self, middleware: Middleware) -> None:
        self._middlewares.append(middleware)

    def add_route(
        self,
        method: str,
        path: str,
        handler: RouteHandler,
        *,
        alias: str | None = None,
    ) -> None:
        self._routes.append(
            Route(
                method=method.upper(),
                path=path,
                handler=handler,
                alias=alias,
            )
        )

    def route(
        self,
        method: str,
        path: str,
        *,
        alias: str | None = None,
    ) -> Callable[[RouteHandler], RouteHandler]:
        def decorator(handler: RouteHandler) -> RouteHandler:
            self.add_route(method, path, handler, alias=alias)
            return handler

        return decorator

    def get(
        self, path: str, *, alias: str | None = None
    ) -> Callable[[RouteHandler], RouteHandler]:
        return self.route("GET", path, alias=alias)

    def post(
        self, path: str, *, alias: str | None = None
    ) -> Callable[[RouteHandler], RouteHandler]:
        return self.route("POST", path, alias=alias)

    def include_router(self, router: Router, *, prefix: str = "") -> None:
        for route in router.routes:
            self._routes.append(
                Route(
                    method=route.method,
                    path=_join_paths(prefix, route.path),
                    handler=route.handler,
                    alias=route.alias,
                    middlewares=route.middlewares,
                )
            )

    @property
    def routes(self) -> tuple[Route, ...]:
        own_middlewares = tuple(self._middlewares)
        return tuple(
            Route(
                method=route.method,
                path=_join_paths(self.prefix, route.path),
                handler=route.handler,
                alias=route.alias,
                middlewares=own_middlewares + route.middlewares,
            )
            for route in self._routes
        )


class ASGIApplication(Router):
    """Top-level ASGI application that dispatches requests to mounted routers."""

    def __init__(self, *, middlewares: Sequence[Middleware] = ()) -> None:
        super().__init__(prefix="", middlewares=middlewares)
        self._routes_by_path: dict[str, dict[str, Route]] = {}
        self._routes_by_alias: dict[str, dict[str, Route]] = {}

    def add_middleware(self, middleware: Middleware) -> None:
        super().add_middleware(middleware)
        self._rebuild_index()

    def add_route(
        self,
        method: str,
        path: str,
        handler: RouteHandler,
        *,
        alias: str | None = None,
    ) -> None:
        super().add_route(method, path, handler, alias=alias)
        self._rebuild_index()

    def include_router(self, router: Router, *, prefix: str = "") -> None:
        super().include_router(router, prefix=prefix)
        self._rebuild_index()

    def _rebuild_index(self) -> None:
        by_path: dict[str, dict[str, Route]] = {}
        by_alias: dict[str, dict[str, Route]] = {}
        for route in self.routes:
            by_path.setdefault(route.path, {})[route.method] = route
            if route.alias:
                by_alias.setdefault(route.alias, {})[route.method] = route
        self._routes_by_path = by_path
        self._routes_by_alias = by_alias

    def _lookup_path(self, raw_path: str) -> dict[str, Route] | None:
        path = raw_path or "/"
        while "//" in path:
            path = path.replace("//", "/")
        trimmed = path.rstrip("/") if path != "/" and path.endswith("/") else path

        collapsed = trimmed
        while collapsed == "/ui/ui" or collapsed.startswith("/ui/ui/"):
            collapsed = collapsed[3:]

        candidates_to_try = [path, trimmed, collapsed]
        if collapsed.startswith("/ui/") and len(collapsed) > 4:
            candidates_to_try.append(collapsed[3:])

        for candidate in candidates_to_try:
            found = self._routes_by_path.get(candidate)
            if found is not None:
                return found
        return None

    def _resolve_candidates(self, ctx: RequestContext) -> dict[str, Route] | None:
        requested_alias = ctx.query_param("route")
        if requested_alias:
            return self._routes_by_alias.get(requested_alias)

        forwarded_path = ctx.query_param("path")
        if forwarded_path:
            found = self._lookup_path(forwarded_path)
            if found is not None:
                return found

        if ctx.path in ("/api", "/api/", "/api/index", "/api/index/"):
            return self._routes_by_alias.get("ui")

        return self._lookup_path(ctx.path)

    async def dispatch(self, ctx: RequestContext) -> None:
        candidates = self._resolve_candidates(ctx)
        if not candidates:
            await ctx.send_json(
                404,
                {
                    "status": "error",
                    "summary": "Không tìm thấy endpoint.",
                    "path": ctx.query_param("path") or ctx.path,
                    "method": ctx.method,
                },
            )
            return

        matched = candidates.get(ctx.method)
        if matched is None:
            allowed = ", ".join(sorted(candidates)).encode("ascii")
            await ctx.send_error(
                405,
                "HTTP method không được hỗ trợ.",
                extra_headers=((b"allow", allowed),),
            )
            return

        endpoint: RouteHandler = matched.handler
        for middleware in reversed(matched.middlewares):
            next_handler = endpoint

            async def wrapped(
                request_ctx: RequestContext,
                mw: Middleware = middleware,
                nxt: RouteHandler = next_handler,
            ) -> None:
                await mw(request_ctx, nxt)

            endpoint = wrapped

        await endpoint(ctx)

    async def __call__(
        self, scope: dict[str, Any], receive: Any, send: Any
    ) -> None:
        if scope.get("type") != "http":
            return
        ctx = RequestContext.from_scope(scope, receive, send)
        await self.dispatch(ctx)


def __getattr__(name: str) -> Any:
    """Lazy backward-compatible export for `from service.router import app`."""
    if name == "app":
        from service.app import app

        return app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
