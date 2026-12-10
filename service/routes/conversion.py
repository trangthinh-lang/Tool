"""VietOps execute and Embed Proxy conversion/format routes."""

import hashlib
import hmac
import os
from typing import Any

from Tool import (
    ConversionError,
    SOURCE_LANGUAGES,
    TARGETS_BY_SOURCE,
    TARGET_NAMES,
    convert_between_languages,
    format_python_code,
)
from service.http import (
    language_for,
    parse_json_object,
    read_json_object,
    read_request_body,
    request_id_for,
    send_json,
)
from service.security import is_fresh_timestamp, verify_proxy_signature


async def handle_execute(
    send: Any,
    receive: Any,
    headers: dict[str, str],
    request_id: str,
    language: str,
) -> None:
    secret = os.environ.get("VIETOPS_SHARED_SECRET")
    if not secret:
        await send_json(
            send,
            503,
            {"status": "error", "summary": "Thiếu cấu hình VIETOPS_SHARED_SECRET."},
            language,
            request_id,
        )
        return

    raw_body = await read_request_body(send, receive, headers, language, request_id)
    if raw_body is None:
        return
    timestamp = headers.get("x-vietops-timestamp", "")
    signature = headers.get("x-vietops-signature", "")
    expected = (
        "sha256="
        + hmac.new(
            secret.encode("utf-8"),
            timestamp.encode("ascii", errors="ignore") + b"." + raw_body,
            hashlib.sha256,
        ).hexdigest()
    )
    if not is_fresh_timestamp(timestamp) or not hmac.compare_digest(
        signature, expected
    ):
        await send_json(
            send,
            401,
            {"status": "error", "summary": "Chữ ký request không hợp lệ."},
            language,
            request_id,
        )
        return

    request_data = await parse_json_object(raw_body, send, language, request_id)
    if request_data is None:
        return
    request_id = request_id_for(headers, request_data)
    language = language_for(headers, request_data)
    await convert_and_respond(send, request_data, request_id, language)


async def handle_embed(
    send: Any,
    receive: Any,
    headers: dict[str, str],
    request_id: str,
    language: str,
    *,
    action: str,
) -> None:
    if not verify_proxy_signature(headers):
        await send_json(
            send,
            401,
            {
                "status": "error",
                "summary": "Yêu cầu giao diện phải đi qua VietOps Embed Proxy.",
            },
            language,
            request_id,
        )
        return

    request_data = await read_json_object(send, receive, headers, language, request_id)
    if request_data is None:
        return
    request_id = request_id_for(headers, request_data)
    language = language_for(headers, request_data)
    if action == "format":
        await format_and_respond(send, request_data, request_id, language)
    else:
        await convert_and_respond(send, request_data, request_id, language)


async def convert_and_respond(
    send: Any,
    request_data: dict[str, Any],
    request_id: str,
    language: str,
) -> None:
    input_data = request_data.get("input")
    if request_data.get("action") != "convert" or not isinstance(input_data, dict):
        await send_json(
            send,
            400,
            {
                "status": "error",
                "summary": 'Yêu cầu action="convert" và input là object.',
            },
            language,
            request_id,
        )
        return
    code = input_data.get("code")
    source_language = input_data.get("sourceLanguage", "python")
    target = input_data.get("target")
    if not isinstance(code, str) or not code.strip():
        await send_json(
            send,
            400,
            {
                "status": "error",
                "summary": "input.code phải là mã nguồn không rỗng.",
            },
            language,
            request_id,
        )
        return
    if (
        not isinstance(source_language, str)
        or source_language not in SOURCE_LANGUAGES
    ):
        await send_json(
            send,
            400,
            {
                "status": "error",
                "summary": "Ngôn ngữ nguồn không hợp lệ.",
            },
            language,
            request_id,
        )
        return
    if target not in TARGETS_BY_SOURCE[source_language]:
        supported = ", ".join(TARGETS_BY_SOURCE[source_language])
        await send_json(
            send,
            400,
            {
                "status": "error",
                "summary": (
                    f"Không hỗ trợ chuyển từ {SOURCE_LANGUAGES[source_language]} "
                    f"sang đích này. Các ngôn ngữ đích hỗ trợ: {supported}."
                ),
            },
            language,
            request_id,
        )
        return

    try:
        converted = convert_between_languages(code, source_language, target)
    except ConversionError as exc:
        await send_json(
            send, 422, {"status": "error", "summary": str(exc)}, language, request_id
        )
        return

    target_name = TARGET_NAMES[target]
    source_name = SOURCE_LANGUAGES[source_language]
    await send_json(
        send,
        200,
        {
            "status": "ok",
            "summary": f"Đã chuyển mã {source_name} sang {target_name}.",
            "output": {"code": converted, "language": target},
        },
        language,
        request_id,
    )


async def format_and_respond(
    send: Any,
    request_data: dict[str, Any],
    request_id: str,
    language: str,
) -> None:
    input_data = request_data.get("input")
    if request_data.get("action") != "format" or not isinstance(input_data, dict):
        await send_json(
            send,
            400,
            {
                "status": "error",
                "summary": 'Yêu cầu action="format" và input là object.',
            },
            language,
            request_id,
        )
        return
    code = input_data.get("code")
    if not isinstance(code, str) or not code.strip():
        await send_json(
            send,
            400,
            {
                "status": "error",
                "summary": "input.code phải là chuỗi Python không rỗng.",
            },
            language,
            request_id,
        )
        return
    try:
        formatted = format_python_code(code)
    except ConversionError as exc:
        await send_json(
            send, 422, {"status": "error", "summary": str(exc)}, language, request_id
        )
        return
    summary = (
        "Python code formatted with Black."
        if language == "en"
        else "Đã định dạng mã Python bằng Black."
    )
    await send_json(
        send,
        200,
        {
            "status": "ok",
            "summary": summary,
            "output": {"code": formatted, "language": "python"},
        },
        language,
        request_id,
    )
