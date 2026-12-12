"""Tests for the modular ASGI router, domain sub-routers, and Vercel aliases."""

from __future__ import annotations

import json
import os
import time
import unittest
from typing import Any
from unittest.mock import patch

from api.index import app as vercel_app
from service.app import create_app
from service.config import SERVICE_SLUG
from service.context import RequestContext
from service.router import ASGIApplication, Router
from service.security import sign_hmac_sha256


async def _call_asgi(
    asgi_app: Any,
    method: str,
    path: str,
    *,
    query_string: str = "",
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> tuple[int, dict[str, str], bytes]:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": query_string.encode("latin-1"),
        "headers": raw_headers,
    }
    sent: list[dict[str, Any]] = []
    consumed = False

    async def receive() -> dict[str, Any]:
        nonlocal consumed
        if not consumed:
            consumed = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await asgi_app(scope, receive, send)
    status = sent[0]["status"]
    resp_headers = {
        k.decode("latin-1").lower(): v.decode("latin-1")
        for k, v in sent[0].get("headers", [])
    }
    resp_body = b"".join(msg.get("body", b"") for msg in sent[1:])
    return status, resp_headers, resp_body


def _proxy_headers(
    secret: str,
    *,
    user_id: str = "u-123",
    user_email: str = "dev@vietops.com",
    user_name: str = "Viet%20Dev",
    user_role: str = "admin",
) -> dict[str, str]:
    ts = str(int(time.time()))
    payload = f"{ts}.{SERVICE_SLUG}.{user_id or 'guest'}.{user_email}".encode("utf-8")
    sig = sign_hmac_sha256(secret, payload)
    headers = {
        "x-vietops-proxy": "1",
        "x-vietops-timestamp": ts,
        "x-vietops-proxy-signature": sig,
        "x-vietops-user-email": user_email,
        "x-vietops-user-name": user_name,
        "x-vietops-user-role": user_role,
    }
    if user_id:
        headers["x-vietops-user-id"] = user_id
    return headers


class CoreRouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_prefix_nesting_middlewares_and_allow_header(self) -> None:
        trace: list[str] = []

        async def outer_mw(ctx: RequestContext, call_next: Any) -> None:
            trace.append("outer")
            await call_next(ctx)

        async def inner_mw(ctx: RequestContext, call_next: Any) -> None:
            trace.append("inner")
            await call_next(ctx)

        items = Router(prefix="/items", middlewares=(inner_mw,))

        @items.get("/", alias="items-list")
        async def list_items(ctx: RequestContext) -> None:
            trace.append("handler")
            await ctx.send_json(200, {"status": "ok", "items": []})

        @items.post("/", alias="items-list")
        async def create_item(ctx: RequestContext) -> None:
            await ctx.send_json(201, {"status": "created"})

        api = Router(prefix="/v2", middlewares=(outer_mw,))
        api.include_router(items)

        test_app = ASGIApplication()
        test_app.include_router(api)

        status, _, body = await _call_asgi(test_app, "GET", "/v2/items/")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["items"], [])
        self.assertEqual(trace, ["outer", "inner", "handler"])

        status, headers, _ = await _call_asgi(test_app, "DELETE", "/v2/items/")
        self.assertEqual(status, 405)
        self.assertEqual(headers["allow"], "GET, POST")

    async def test_backward_compatible_router_app_export(self) -> None:
        from service.router import app as compat_app

        self.assertIs(vercel_app, compat_app)


class ApplicationRoutesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.secret = "test-shared-secret"

    async def test_ui_routes_and_vercel_alias(self) -> None:
        for path, qs in [("/", ""), ("/ui", ""), ("/ui/", ""), ("/api", "route=ui")]:
            with self.subTest(path=path, qs=qs):
                status, headers, body = await _call_asgi(
                    self.app, "GET", path, query_string=qs
                )
                self.assertEqual(status, 200)
                self.assertIn("text/html", headers["content-type"])
                self.assertIn("content-security-policy", headers)
                self.assertIn(b"<!doctype html>", body)
                self.assertIn(b'<select id="source-language">', body)
                self.assertIn(b'<select id="target">', body)
                self.assertNotIn(b'<select id="source-language" disabled>', body)
                self.assertNotIn(b'<select id="target" disabled>', body)

    async def test_unknown_path_and_wrong_method(self) -> None:
        status, _, _ = await _call_asgi(self.app, "GET", "/does-not-exist")
        self.assertEqual(status, 404)

        status, _, _ = await _call_asgi(self.app, "GET", "/api", query_string="route=nope")
        self.assertEqual(status, 404)

        status, headers, _ = await _call_asgi(self.app, "POST", "/health")
        self.assertEqual(status, 405)
        self.assertEqual(headers["allow"], "GET")

        status, headers, _ = await _call_asgi(
            self.app, "GET", "/api", query_string="route=execute"
        )
        self.assertEqual(status, 405)
        self.assertEqual(headers["allow"], "POST")

    async def test_health_endpoint_auth_and_response(self) -> None:
        # Unconfigured secret returns 200 healthy (no 503 blocking VietOps)
        with patch.dict(os.environ, {}, clear=True):
            status, _, body = await _call_asgi(self.app, "GET", "/health")
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data["status"], "healthy")
            self.assertFalse(data["signatureVerified"])

        with patch.dict(os.environ, {"VIETOPS_SHARED_SECRET": f" {self.secret}\n"}):
            # Default behavior (matching VietOps NetOps sample): returns 200 with signatureVerified=False
            status, _, body = await _call_asgi(self.app, "GET", "/health")
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data["status"], "healthy")
            self.assertFalse(data["signatureVerified"])

            # With REQUIRE_HEALTH_SIGNATURE=1, unsigned health check returns 401 with reason
            with patch.dict(os.environ, {"REQUIRE_HEALTH_SIGNATURE": "1"}):
                status, _, body = await _call_asgi(self.app, "GET", "/health")
                self.assertEqual(status, 401)
                self.assertEqual(json.loads(body)["reason"], "stale_or_invalid_timestamp")

            # Valid HMAC with unix seconds + uppercase hex (with or without x-vietops-health-check)
            ts = str(int(time.time()))
            sig = sign_hmac_sha256(self.secret, f"{ts}.health".encode("utf-8")).upper()
            headers = {
                "x-vietops-health-check": "1",
                "x-vietops-timestamp": ts,
                "x-vietops-signature": sig,
            }
            for path, qs in [("/health", ""), ("/health/", ""), ("/ui/health", ""), ("/api", "route=health")]:
                status, _, body = await _call_asgi(
                    self.app, "GET", path, query_string=qs, headers=headers
                )
                self.assertEqual(status, 200)
                data = json.loads(body)
                self.assertEqual(data["status"], "healthy")
                self.assertTrue(data["signatureVerified"])
                self.assertNotIn("requestId", data)

            # Valid HMAC without x-vietops-health-check header and with unix milliseconds
            ts_ms = str(int(time.time() * 1000))
            sig_ms = sign_hmac_sha256(self.secret, f"{ts_ms}.health".encode("utf-8"))
            status, _, _ = await _call_asgi(
                self.app,
                "GET",
                "/health",
                headers={
                    "x-vietops-timestamp": ts_ms,
                    "x-vietops-signature": sig_ms,
                },
            )
            self.assertEqual(status, 200)

            # Fallback empty-body payload "<ts>." also accepted
            sig_empty = sign_hmac_sha256(self.secret, f"{ts}.".encode("utf-8"))
            status, _, _ = await _call_asgi(
                self.app,
                "GET",
                "/health",
                headers={
                    "x-vietops-health-check": "1",
                    "x-vietops-timestamp": ts,
                    "x-vietops-signature": sig_empty,
                },
            )
            self.assertEqual(status, 200)

    async def test_v1_execute_endpoint(self) -> None:
        payload = json.dumps(
            {
                "action": "convert",
                "input": {
                    "code": 'name = "VietOps"\nprint(name)',
                    "sourceLanguage": "python",
                    "target": "js",
                },
            }
        ).encode("utf-8")

        with patch.dict(os.environ, {}, clear=True):
            status, _, _ = await _call_asgi(
                self.app, "POST", "/v1/execute", body=payload
            )
            self.assertEqual(status, 503)

        with patch.dict(os.environ, {"VIETOPS_SHARED_SECRET": self.secret}):
            ts = str(int(time.time()))
            sig = sign_hmac_sha256(
                self.secret, ts.encode("ascii") + b"." + payload
            )
            headers = {
                "x-vietops-timestamp": ts,
                "x-vietops-signature": sig,
            }
            for path, qs in [("/v1/execute", ""), ("/api", "route=execute")]:
                status, _, body = await _call_asgi(
                    self.app,
                    "POST",
                    path,
                    query_string=qs,
                    headers=headers,
                    body=payload,
                )
                self.assertEqual(status, 200)
                data = json.loads(body)
                self.assertEqual(data["status"], "ok")
                self.assertEqual(data["output"]["language"], "js")
                self.assertIn("console.log", data["output"]["code"])

    async def test_ui_api_session_convert_and_format(self) -> None:
        with patch.dict(os.environ, {"VIETOPS_SHARED_SECRET": self.secret}):
            # Default non-blocking mode returns guest session so dropdowns & convert work immediately
            status, headers, body = await _call_asgi(self.app, "GET", "/ui/api/session")
            self.assertEqual(status, 200)
            self.assertEqual(headers["cache-control"], "no-store")
            self.assertEqual(json.loads(body)["user"]["id"], "guest")

            # Strict mode with REQUIRE_PROXY_AUTH=1 blocks unauthenticated calls with 401
            with patch.dict(os.environ, {"REQUIRE_PROXY_AUTH": "1"}):
                status, headers, _ = await _call_asgi(self.app, "GET", "/ui/api/session")
                self.assertEqual(status, 401)
                self.assertEqual(headers["cache-control"], "no-store")

                status, _, _ = await _call_asgi(
                    self.app, "POST", "/ui/api/convert", body=b"{}"
                )
                self.assertEqual(status, 401)

            # Authenticated session
            auth = _proxy_headers(self.secret)
            status, headers, body = await _call_asgi(
                self.app, "GET", "/api", query_string="route=ui-session", headers=auth
            )
            self.assertEqual(status, 200)
            self.assertEqual(headers["cache-control"], "no-store")
            data = json.loads(body)
            self.assertEqual(data["user"]["id"], "u-123")
            self.assertEqual(data["user"]["name"], "Viet Dev")

            # Authenticated convert
            convert_body = json.dumps(
                {
                    "action": "convert",
                    "input": {
                        "code": 'let x = 42;\nconsole.log(x);',
                        "sourceLanguage": "js",
                        "target": "python",
                    },
                }
            ).encode("utf-8")
            status, _, body = await _call_asgi(
                self.app,
                "POST",
                "/ui/api/convert",
                headers=auth,
                body=convert_body,
            )
            self.assertEqual(status, 200)
            self.assertIn("print(x)", json.loads(body)["output"]["code"])

            # Authenticated format via Vercel alias
            format_body = json.dumps(
                {"action": "format", "input": {"code": "x=1+2\nprint( x )"}}
            ).encode("utf-8")
            status, _, body = await _call_asgi(
                self.app,
                "POST",
                "/api",
                query_string="route=ui-format",
                headers=auth,
                body=format_body,
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["output"]["code"], "x = 1 + 2\nprint(x)\n")


if __name__ == "__main__":
    unittest.main()
