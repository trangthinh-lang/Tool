"""Typed ASGI request context passed to route handlers and middlewares."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs

from service.http import (
    language_for,
    parse_json_object,
    read_json_object,
    read_request_body,
    request_id_for,
    send_html,
    send_json,
)


@dataclass
class RequestContext:
    """Encapsulates ASGI request metadata and response helpers."""

    scope: dict[str, Any]
    receive: Any
    send: Any
    method: str
    path: str
    headers: dict[str, str]
    query: dict[str, list[str]]
    language: str
    request_id: str

    @classmethod
    def from_scope(
        cls, scope: dict[str, Any], receive: Any, send: Any
    ) -> RequestContext:
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        return cls(
            scope=scope,
            receive=receive,
            send=send,
            method=str(scope.get("method", "")).upper(),
            path=str(scope.get("path", "")),
            headers=headers,
            query=query,
            language=language_for(headers),
            request_id=request_id_for(headers, {}),
        )

    def header(self, name: str, default: str = "") -> str:
        return self.headers.get(name.lower(), default)

    def query_param(self, name: str, default: str = "") -> str:
        values = self.query.get(name)
        return values[0] if values else default

    def update_from_payload(self, payload: dict[str, Any]) -> None:
        self.request_id = request_id_for(self.headers, payload)
        self.language = language_for(self.headers, payload)

    async def read_raw_body(self) -> bytes | None:
        return await read_request_body(
            self.send, self.receive, self.headers, self.language, self.request_id
        )

    async def parse_json(self, raw_body: bytes) -> dict[str, Any] | None:
        return await parse_json_object(
            raw_body, self.send, self.language, self.request_id
        )

    async def read_json(self) -> dict[str, Any] | None:
        return await read_json_object(
            self.send, self.receive, self.headers, self.language, self.request_id
        )

    async def send_json(
        self,
        status_code: int,
        body: dict[str, Any],
        *,
        include_metadata: bool = True,
        extra_headers: tuple[tuple[bytes, bytes], ...] = (),
    ) -> None:
        await send_json(
            self.send,
            status_code,
            body,
            self.language,
            self.request_id,
            include_metadata=include_metadata,
            extra_headers=extra_headers,
        )

    async def send_error(
        self,
        status_code: int,
        summary: str,
        *,
        extra_headers: tuple[tuple[bytes, bytes], ...] = (),
    ) -> None:
        await self.send_json(
            status_code,
            {"status": "error", "summary": summary},
            extra_headers=extra_headers,
        )

    async def send_html(
        self,
        html: str,
        *,
        status_code: int = 200,
        extra_headers: tuple[tuple[bytes, bytes], ...] = (),
    ) -> None:
        await send_html(
            self.send,
            html,
            self.language,
            status_code=status_code,
            extra_headers=extra_headers,
        )
