"""Shared ASGI request and response helpers."""

import json
import secrets
from datetime import datetime, timezone
from typing import Any

from service.config import MAX_BODY_BYTES


async def read_body(receive: Any) -> bytes | None:
    chunks: list[bytes] = []
    total = 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return None
        chunk = message.get("body", b"")
        total += len(chunk)
        if total > MAX_BODY_BYTES:
            return b"x" * (MAX_BODY_BYTES + 1)
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks)


async def read_request_body(
    send: Any,
    receive: Any,
    headers: dict[str, str],
    language: str,
    request_id: str,
) -> bytes | None:
    content_length = headers.get("content-length")
    if content_length is not None:
        try:
            declared_length = int(content_length)
        except ValueError:
            await send_json(
                send,
                400,
                {"status": "error", "summary": "Content-Length không hợp lệ."},
                language,
                request_id,
            )
            return None
        if declared_length < 0:
            await send_json(
                send,
                400,
                {"status": "error", "summary": "Content-Length không hợp lệ."},
                language,
                request_id,
            )
            return None
        if declared_length > MAX_BODY_BYTES:
            await send_json(
                send,
                413,
                {"status": "error", "summary": "Body vượt quá giới hạn 1 MB."},
                language,
                request_id,
            )
            return None

    raw_body = await read_body(receive)
    if raw_body is None:
        return None
    if len(raw_body) > MAX_BODY_BYTES:
        await send_json(
            send,
            413,
            {"status": "error", "summary": "Body vượt quá giới hạn 1 MB."},
            language,
            request_id,
        )
        return None
    return raw_body


async def parse_json_object(
    raw_body: bytes,
    send: Any,
    language: str,
    request_id: str,
) -> dict[str, Any] | None:
    try:
        parsed_body = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        await send_json(
            send,
            400,
            {"status": "error", "summary": "Body phải là JSON hợp lệ."},
            language,
            request_id,
        )
        return None
    if not isinstance(parsed_body, dict):
        await send_json(
            send,
            400,
            {"status": "error", "summary": "Body JSON phải là object."},
            language,
            request_id,
        )
        return None
    return parsed_body


async def read_json_object(
    send: Any,
    receive: Any,
    headers: dict[str, str],
    language: str,
    request_id: str,
) -> dict[str, Any] | None:
    raw_body = await read_request_body(send, receive, headers, language, request_id)
    if raw_body is None:
        return None
    return await parse_json_object(raw_body, send, language, request_id)


async def send_json(
    send: Any,
    status_code: int,
    body: dict[str, Any],
    language: str,
    request_id: str,
    *,
    include_metadata: bool = True,
    extra_headers: tuple[tuple[bytes, bytes], ...] = (),
) -> None:
    response_body = dict(body)
    if include_metadata:
        response_body["requestId"] = request_id
        response_body["lang"] = language
        response_body["timestamp"] = (
            datetime.now(timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
    encoded = json.dumps(response_body, ensure_ascii=False).encode("utf-8")
    response_headers = [
        (b"server", b"VIETOPS Server"),
        (b"x-powered-by", b"ASP.NET"),
        (b"content-language", language.encode("ascii")),
        (b"content-type", b"application/json; charset=utf-8"),
        (b"content-length", str(len(encoded)).encode("ascii")),
    ]
    response_headers.extend(extra_headers)
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": response_headers,
        }
    )
    await send({"type": "http.response.body", "body": encoded})


async def send_html(
    send: Any,
    html: str,
    language: str,
    *,
    status_code: int = 200,
    extra_headers: tuple[tuple[bytes, bytes], ...] = (),
) -> None:
    encoded = html.encode("utf-8")
    response_headers = [
        (b"server", b"VIETOPS Server"),
        (b"x-powered-by", b"ASP.NET"),
        (b"content-language", language.encode("ascii")),
        (b"content-type", b"text/html; charset=utf-8"),
        (b"content-length", str(len(encoded)).encode("ascii")),
    ]
    response_headers.extend(extra_headers)
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": response_headers,
        }
    )
    await send({"type": "http.response.body", "body": encoded})


def language_for(
    headers: dict[str, str], request_data: dict[str, Any] | None = None
) -> str:
    context = request_data.get("context") if isinstance(request_data, dict) else None
    context_language = context.get("lang") if isinstance(context, dict) else None
    requested = (
        headers.get("x-lang")
        or headers.get("x-language")
        or headers.get("accept-language")
        or context_language
        or "vi"
    )
    return (
        "en"
        if isinstance(requested, str) and requested.lower().startswith("en")
        else "vi"
    )


def request_id_for(headers: dict[str, str], request_data: dict[str, Any]) -> str:
    request_id = headers.get("x-vietops-request-id")
    if not request_id:
        context = request_data.get("context")
        request_id = context.get("requestId") if isinstance(context, dict) else None
    if isinstance(request_id, str) and request_id and len(request_id) <= 128:
        return request_id
    return "vops_" + secrets.token_hex(8)
