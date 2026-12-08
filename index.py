"""Vercel ASGI entry point for the VietOps code-conversion microservice."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs

from Tool import ConversionError, Converter


MAX_BODY_BYTES = 1_000_000
SIGNATURE_TOLERANCE_SECONDS = 300
SERVICE_SLUG = os.environ.get("VIETOPS_TOOL_SLUG", "python-code-converter")
SERVICE_VERSION = "1.0.0"
STARTED_AT = time.time()


async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
    if scope["type"] != "http":
        return

    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    language = _language(headers)
    request_data: dict[str, Any] = {}
    request_id = _request_id(headers, request_data)
    path = scope.get("path", "")
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    route = query.get("route", [""])[0]
    if route not in ("health", "execute"):
        if path == "/health":
            route = "health"
        elif path == "/v1/execute":
            route = "execute"
        else:
            route = ""

    if route == "health" and scope["method"] == "GET":
        secret = os.environ.get("VIETOPS_SHARED_SECRET")
        if not secret:
            await _send_json(
                send,
                503,
                {"status": "error", "summary": "Thiếu cấu hình VIETOPS_SHARED_SECRET."},
                language,
                request_id,
            )
            return
        timestamp = headers.get("x-vietops-timestamp", "")
        signature = headers.get("x-vietops-signature", "")
        expected = "sha256=" + hmac.new(
            secret.encode("utf-8"),
            f"{timestamp}.health".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if (
            headers.get("x-vietops-health-check") != "1"
            or not _is_fresh_timestamp(timestamp)
            or not hmac.compare_digest(signature, expected)
        ):
            await _send_json(
                send,
                401,
                {"status": "error", "summary": "Chữ ký health check không hợp lệ."},
                language,
                request_id,
            )
            return
        await _send_json(
            send,
            200,
            {
                "status": "healthy",
                "service": SERVICE_SLUG,
                "version": SERVICE_VERSION,
                "uptimeSeconds": int(time.time() - STARTED_AT),
                "capabilities": ["FORM_API"],
            },
            language,
            request_id,
            include_metadata=False,
        )
        return

    if route != "execute" or scope["method"] != "POST":
        await _send_json(
            send,
            404 if route == "" else 405,
            {"status": "error", "summary": "Không tìm thấy endpoint." if route == "" else "HTTP method không được hỗ trợ."},
            language,
            request_id,
            extra_headers=((b"allow", b"GET" if route == "health" else b"POST"),) if route else (),
        )
        return

    secret = os.environ.get("VIETOPS_SHARED_SECRET")
    if not secret:
        await _send_json(
            send,
            503,
            {"status": "error", "summary": "Thiếu cấu hình VIETOPS_SHARED_SECRET."},
            language,
            request_id,
        )
        return

    content_length = headers.get("content-length")
    if content_length is not None:
        try:
            declared_length = int(content_length)
        except ValueError:
            await _send_json(
                send, 400, {"status": "error", "summary": "Content-Length không hợp lệ."}, language, request_id
            )
            return
        if declared_length < 0:
            await _send_json(
                send, 400, {"status": "error", "summary": "Content-Length không hợp lệ."}, language, request_id
            )
            return
        if declared_length > MAX_BODY_BYTES:
            await _send_json(
                send, 413, {"status": "error", "summary": "Body vượt quá giới hạn 1 MB."}, language, request_id
            )
            return

    raw_body = await _read_body(receive)
    if raw_body is None:
        return
    if len(raw_body) > MAX_BODY_BYTES:
        await _send_json(
            send, 413, {"status": "error", "summary": "Body vượt quá giới hạn 1 MB."}, language, request_id
        )
        return

    timestamp = headers.get("x-vietops-timestamp", "")
    signature = headers.get("x-vietops-signature", "")
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("ascii", errors="ignore") + b"." + raw_body,
        hashlib.sha256,
    ).hexdigest()
    if not _is_fresh_timestamp(timestamp) or not hmac.compare_digest(signature, expected):
        await _send_json(
            send, 401, {"status": "error", "summary": "Chữ ký request không hợp lệ."}, language, request_id
        )
        return

    try:
        parsed_body = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        await _send_json(
            send, 400, {"status": "error", "summary": "Body phải là JSON hợp lệ."}, language, request_id
        )
        return
    if not isinstance(parsed_body, dict):
        await _send_json(
            send, 400, {"status": "error", "summary": "Body JSON phải là object."}, language, request_id
        )
        return
    request_data = parsed_body
    request_id = _request_id(headers, request_data)
    language = _language(headers, request_data)

    input_data = request_data.get("input")
    if request_data.get("action") != "convert" or not isinstance(input_data, dict):
        await _send_json(
            send,
            400,
            {"status": "error", "summary": 'Yêu cầu action="convert" và input là object.'},
            language,
            request_id,
        )
        return
    code = input_data.get("code")
    target = input_data.get("target")
    if not isinstance(code, str) or not code.strip():
        await _send_json(
            send, 400, {"status": "error", "summary": "input.code phải là chuỗi Python không rỗng."}, language, request_id
        )
        return
    if target not in ("cpp", "js"):
        await _send_json(
            send, 400, {"status": "error", "summary": 'input.target phải là "cpp" hoặc "js".'}, language, request_id
        )
        return

    try:
        converted = Converter(target).convert(code)
    except ConversionError as exc:
        await _send_json(send, 422, {"status": "error", "summary": str(exc)}, language, request_id)
        return

    target_name = "C++" if target == "cpp" else "JavaScript"
    await _send_json(
        send,
        200,
        {
            "status": "ok",
            "summary": f"Đã chuyển mã Python sang {target_name}.",
            "output": {"code": converted, "language": target},
        },
        language,
        request_id,
    )


async def _read_body(receive: Any) -> bytes | None:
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


async def _send_json(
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
            datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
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
    await send({"type": "http.response.start", "status": status_code, "headers": response_headers})
    await send({"type": "http.response.body", "body": encoded})


def _language(headers: dict[str, str], request_data: dict[str, Any] | None = None) -> str:
    context = request_data.get("context") if isinstance(request_data, dict) else None
    context_language = context.get("lang") if isinstance(context, dict) else None
    requested = (
        headers.get("x-lang")
        or headers.get("x-language")
        or headers.get("accept-language")
        or context_language
        or "vi"
    )
    return "en" if isinstance(requested, str) and requested.lower().startswith("en") else "vi"


def _request_id(headers: dict[str, str], request_data: dict[str, Any]) -> str:
    request_id = headers.get("x-vietops-request-id")
    if not request_id:
        context = request_data.get("context")
        request_id = context.get("requestId") if isinstance(context, dict) else None
    if isinstance(request_id, str) and request_id and len(request_id) <= 128:
        return request_id
    return "vops_" + secrets.token_hex(8)


def _is_fresh_timestamp(value: str) -> bool:
    if not value.isascii() or not value.isdecimal() or len(value) > 12:
        return False
    return abs(int(time.time()) - int(value)) <= SIGNATURE_TOLERANCE_SECONDS
