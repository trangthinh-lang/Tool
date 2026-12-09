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

from Tool import ConversionError, SUPPORTED_TARGETS, TARGET_NAMES, convert_code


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
    if route not in ("health", "execute", "ui", "ui-convert"):
        if path == "/health":
            route = "health"
        elif path == "/v1/execute":
            route = "execute"
        elif path in ("/ui", "/ui/"):
            route = "ui"
        elif path == "/ui/api/convert":
            route = "ui-convert"
        else:
            route = ""

    if route == "ui" and scope["method"] == "GET":
        await _send_ui(send, language)
        return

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
                "capabilities": ["FORM_API", "EMBED_PROXY"],
            },
            language,
            request_id,
            include_metadata=False,
        )
        return

    if route == "ui-convert" and scope["method"] == "POST":
        if not _verify_proxy_signature(headers):
            await _send_json(
                send,
                401,
                {"status": "error", "summary": "Yêu cầu giao diện phải đi qua VietOps Embed Proxy."},
                language,
                request_id,
            )
            return
        await _handle_conversion_request(send, receive, headers, request_id, language)
        return

    if route != "execute" or scope["method"] != "POST":
        allowed_method = b"GET" if route in ("health", "ui") else b"POST"
        await _send_json(
            send,
            404 if route == "" else 405,
            {"status": "error", "summary": "Không tìm thấy endpoint." if route == "" else "HTTP method không được hỗ trợ."},
            language,
            request_id,
            extra_headers=((b"allow", allowed_method),) if route else (),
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

    await _convert_and_respond(send, request_data, request_id, language)


async def _handle_conversion_request(
    send: Any,
    receive: Any,
    headers: dict[str, str],
    request_id: str,
    language: str,
) -> None:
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
    await _convert_and_respond(send, request_data, request_id, language)


async def _convert_and_respond(
    send: Any,
    request_data: dict[str, Any],
    request_id: str,
    language: str,
) -> None:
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
    if target not in SUPPORTED_TARGETS:
        supported = ", ".join(SUPPORTED_TARGETS)
        await _send_json(send, 400, {"status": "error", "summary": f"Ngôn ngữ đích không hợp lệ. Hỗ trợ: {supported}."}, language, request_id)
        return

    try:
        converted = convert_code(code, target)
    except ConversionError as exc:
        await _send_json(send, 422, {"status": "error", "summary": str(exc)}, language, request_id)
        return

    target_name = TARGET_NAMES[target]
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


def _verify_proxy_signature(headers: dict[str, str]) -> bool:
    secret = os.environ.get("VIETOPS_SHARED_SECRET")
    timestamp = headers.get("x-vietops-timestamp", "")
    if (
        not secret
        or headers.get("x-vietops-proxy") != "1"
        or not _is_fresh_timestamp(timestamp)
    ):
        return False
    slug = headers.get("x-vietops-tool-slug") or SERVICE_SLUG
    raw_user_id = headers.get("x-vietops-user-id", "")
    user_id = raw_user_id or "guest"
    user_email = headers.get("x-vietops-user-email", "")
    payloads = [f"{timestamp}.{slug}.{user_id}.{user_email}"]
    if not raw_user_id:
        payloads.append(f"{timestamp}.{slug}.guest.")

    signature = headers.get("x-vietops-proxy-signature", "")
    for payload in payloads:
        expected = "sha256=" + hmac.new(
            secret.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if hmac.compare_digest(signature, expected):
            return True
    return False


async def _send_ui(send: Any, language: str) -> None:
    encoded = _ui_html(language).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"server", b"VIETOPS Server"),
                (b"x-powered-by", b"ASP.NET"),
                (b"content-language", language.encode("ascii")),
                (b"content-type", b"text/html; charset=utf-8"),
                (b"content-security-policy", b"default-src 'none'; script-src 'unsafe-inline' https://cdnjs.cloudflare.com; style-src 'unsafe-inline' https://cdnjs.cloudflare.com; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors https://vietops.com"),
                (b"x-content-type-options", b"nosniff"),
                (b"content-length", str(len(encoded)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": encoded})


def _ui_html(language: str) -> str:
    title = "Python Code Converter" if language == "en" else "Công cụ chuyển đổi mã Python"
    description = (
        "Edit Python in the code editor, then transpile it to JavaScript or a py2many target."
        if language == "en"
        else "Nhập mã trong editor rồi chuyển Python sang JavaScript hoặc các ngôn ngữ py2many hỗ trợ."
    )
    convert_label = "Convert code" if language == "en" else "Chuyển đổi mã"
    source_label = "Python source code" if language == "en" else "Mã nguồn Python"
    target_label = "Output language" if language == "en" else "Ngôn ngữ đích"
    result_label = "Converted code" if language == "en" else "Mã sau chuyển đổi"
    return f"""<!doctype html>
<html lang="{language}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.css">
  <style>
    :root {{ color-scheme: light dark; font-family: system-ui, sans-serif; }}
    body {{ max-width: 900px; margin: 0 auto; padding: 24px; }}
    h1 {{ font-size: 1.5rem; }}
    p, label {{ line-height: 1.5; }}
    textarea, select {{ box-sizing: border-box; width: 100%; margin: 8px 0 16px; padding: 12px; border: 1px solid #8886; border-radius: 8px; font: 14px/1.5 ui-monospace, monospace; }}
    .CodeMirror {{ height: 340px; margin: 8px 0 16px; border: 1px solid #8886; border-radius: 8px; font: 14px/1.5 ui-monospace, monospace; }}
    .CodeMirror-gutters {{ border-right: 1px solid #8886; }}
    .CodeMirror pre.CodeMirror-line {{ padding-left: 8px; }}
    @media (prefers-color-scheme: dark) {{
      .CodeMirror, .CodeMirror-gutters {{ background: #17191f; color: #e6e8ef; }}
      .CodeMirror-gutters {{ border-color: #3a3d46; }}
      .CodeMirror-cursor {{ border-left-color: #e6e8ef; }}
    }}
    button {{ padding: 10px 16px; border: 0; border-radius: 8px; cursor: pointer; font-weight: 600; }}
    button:disabled {{ cursor: wait; opacity: .65; }}
    pre {{ min-height: 80px; padding: 12px; border-radius: 8px; background: #8882; white-space: pre-wrap; overflow-wrap: anywhere; }}
    #message {{ min-height: 1.5em; }}
  </style>
</head>
<body>
  <main>
    <h1>{title}</h1>
    <p>{description}</p>
    <form id="convert-form">
      <label for="source">{source_label}</label>
      <textarea id="source" spellcheck="false">name = "VietOps"
print(name)</textarea>
      <label for="target">{target_label}</label>
      <select id="target">
        <option value="js">JavaScript (basic)</option>
        <optgroup label="py2many">
          <option value="cpp">C++</option>
          <option value="rust">Rust</option>
          <option value="go">Go (beta)</option>
          <option value="julia">Julia (beta)</option>
          <option value="kotlin">Kotlin (beta)</option>
          <option value="nim">Nim (beta)</option>
          <option value="dart">Dart (beta)</option>
          <option value="dlang">D (beta)</option>
          <option value="vlang">V (beta)</option>
        </optgroup>
        <optgroup label="Experimental / limited py2many targets">
          <option value="lean">Lean (proof of concept)</option>
          <option value="mojo">Mojo (experimental)</option>
          <option value="zig">Zig (experimental)</option>
          <option value="smt">SMT (limited)</option>
        </optgroup>
      </select>
      <button id="submit" type="submit">{convert_label}</button>
    </form>
    <p id="message" role="status" aria-live="polite"></p>
    <h2>{result_label}</h2>
    <pre id="result"><code></code></pre>
  </main>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.js"></script>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/mode/python/python.min.js"></script>
  <script>
    const form = document.getElementById('convert-form');
    const button = document.getElementById('submit');
    const message = document.getElementById('message');
    const result = document.querySelector('#result code');
    const sourceField = document.getElementById('source');
    const editor = window.CodeMirror
      ? CodeMirror.fromTextArea(sourceField, {{
          mode: 'python',
          lineNumbers: true,
          indentUnit: 4,
          tabSize: 4,
          indentWithTabs: false,
          lineWrapping: true
        }})
      : null;
    if (editor) {{
      editor.getWrapperElement().setAttribute('role', 'textbox');
      editor.getWrapperElement().setAttribute('aria-label', {json.dumps(source_label, ensure_ascii=False)});
      editor.getWrapperElement().setAttribute('aria-multiline', 'true');
    }}
    form.addEventListener('submit', async (event) => {{
      event.preventDefault();
      button.disabled = true;
      message.textContent = '';
      result.textContent = '';
      try {{
        const basePath = location.pathname.endsWith('/') ? location.pathname : location.pathname + '/';
        const response = await fetch(basePath + 'api/convert', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json', 'X-Lang': document.documentElement.lang }},
          body: JSON.stringify({{
            action: 'convert',
            input: {{
              code: editor ? editor.getValue() : sourceField.value,
              target: document.getElementById('target').value
            }}
          }})
        }});
        const data = await response.json();
        if (!response.ok || data.status !== 'ok') {{
          throw new Error(data.summary || 'Conversion failed');
        }}
        result.textContent = data.output.code;
      }} catch (error) {{
        message.textContent = error.message;
      }} finally {{
        button.disabled = false;
      }}
    }});
  </script>
</body>
</html>"""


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
