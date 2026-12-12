"""Business logic for code conversion and Python formatting."""

from __future__ import annotations

from typing import Any

from Tool import (
    ConversionError,
    SOURCE_LANGUAGES,
    TARGETS_BY_SOURCE,
    TARGET_NAMES,
    convert_between_languages,
    format_python_code,
)


def execute_conversion(request_data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Validate a convert payload and run the local transpiler."""
    input_data = request_data.get("input")
    if request_data.get("action") != "convert" or not isinstance(input_data, dict):
        return (
            400,
            {
                "status": "error",
                "summary": 'Yêu cầu action="convert" và input là object.',
            },
        )

    code = input_data.get("code")
    source_language = input_data.get("sourceLanguage", "python")
    target = input_data.get("target")

    if not isinstance(code, str) or not code.strip():
        return (
            400,
            {
                "status": "error",
                "summary": "input.code phải là mã nguồn không rỗng.",
            },
        )
    if (
        not isinstance(source_language, str)
        or source_language not in SOURCE_LANGUAGES
    ):
        return (
            400,
            {
                "status": "error",
                "summary": "Ngôn ngữ nguồn không hợp lệ.",
            },
        )
    if target not in TARGETS_BY_SOURCE[source_language]:
        supported = ", ".join(TARGETS_BY_SOURCE[source_language])
        return (
            400,
            {
                "status": "error",
                "summary": (
                    f"Không hỗ trợ chuyển từ {SOURCE_LANGUAGES[source_language]} "
                    f"sang đích này. Các ngôn ngữ đích hỗ trợ: {supported}."
                ),
            },
        )

    try:
        converted = convert_between_languages(code, source_language, target)
    except ConversionError as exc:
        return 422, {"status": "error", "summary": str(exc)}

    target_name = TARGET_NAMES[target]
    source_name = SOURCE_LANGUAGES[source_language]
    return (
        200,
        {
            "status": "ok",
            "summary": f"Đã chuyển mã {source_name} sang {target_name}.",
            "output": {"code": converted, "language": target},
        },
    )


def execute_format(
    request_data: dict[str, Any], language: str
) -> tuple[int, dict[str, Any]]:
    """Validate a format payload and format Python code with Black."""
    input_data = request_data.get("input")
    if request_data.get("action") != "format" or not isinstance(input_data, dict):
        return (
            400,
            {
                "status": "error",
                "summary": 'Yêu cầu action="format" và input là object.',
            },
        )

    code = input_data.get("code")
    if not isinstance(code, str) or not code.strip():
        return (
            400,
            {
                "status": "error",
                "summary": "input.code phải là chuỗi Python không rỗng.",
            },
        )

    try:
        formatted = format_python_code(code)
    except ConversionError as exc:
        return 422, {"status": "error", "summary": str(exc)}

    summary = (
        "Python code formatted with Black."
        if language == "en"
        else "Đã định dạng mã Python bằng Black."
    )
    return (
        200,
        {
            "status": "ok",
            "summary": summary,
            "output": {"code": formatted, "language": "python"},
        },
    )
