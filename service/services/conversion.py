"""Business logic for code conversion and Python formatting."""

from __future__ import annotations

from typing import Any

from Tool import (
    ASSEMBLY_ALL_TARGET,
    ConversionError,
    SOURCE_LANGUAGES,
    TARGETS_BY_SOURCE,
    TARGET_NAMES,
    convert_between_languages,
    convert_between_languages_multi,
    format_python_code,
    normalize_target,
)


def execute_conversion(request_data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Validate a convert payload and run the local transpiler (1-to-1 or Many-to-N)."""
    action = request_data.get("action")
    input_data = request_data.get("input")
    if action not in ("convert", "convert_multi") or not isinstance(input_data, dict):
        return (
            400,
            {
                "status": "error",
                "summary": 'Yêu cầu action="convert" (hoặc "convert_multi") và input là object.',
            },
        )

    code = input_data.get("code")
    source_language = input_data.get("sourceLanguage", "python")
    raw_target = input_data.get("target")
    raw_targets = input_data.get("targets")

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

    source_name = SOURCE_LANGUAGES[source_language]
    resolved_single = normalize_target(raw_target) if isinstance(raw_target, str) else ""

    # Many-to-N multi-target path (`input.targets` list OR `target="asm_all"`)
    is_multi = (
        action == "convert_multi"
        or (isinstance(raw_targets, list) and len(raw_targets) > 0)
        or resolved_single == ASSEMBLY_ALL_TARGET
    )
    if is_multi:
        target_list = (
            raw_targets
            if isinstance(raw_targets, list) and len(raw_targets) > 0
            else [resolved_single or ASSEMBLY_ALL_TARGET]
        )
        for item in target_list:
            norm = normalize_target(item) if isinstance(item, str) else ""
            if norm not in TARGETS_BY_SOURCE[source_language]:
                supported = ", ".join(TARGETS_BY_SOURCE[source_language])
                return (
                    400,
                    {
                        "status": "error",
                        "summary": (
                            f"Không hỗ trợ chuyển từ {source_name} sang đích '{item}'. "
                            f"Các ngôn ngữ đích hỗ trợ: {supported}."
                        ),
                    },
                )
        try:
            results = convert_between_languages_multi(code, source_language, target_list)
        except ConversionError as exc:
            return 422, {"status": "error", "summary": str(exc)}

        combined = "\n\n".join(out.rstrip() for out in results.values()) + "\n"
        structured_targets = {
            key: {"code": out, "language": key, "name": TARGET_NAMES.get(key, key)}
            for key, out in results.items()
        }
        names = ", ".join(TARGET_NAMES.get(k, k) for k in results)
        return (
            200,
            {
                "status": "ok",
                "summary": f"Đã chuyển mã {source_name} sang {len(results)} đích ({names}).",
                "output": {
                    "code": combined,
                    "language": ASSEMBLY_ALL_TARGET
                    if resolved_single == ASSEMBLY_ALL_TARGET
                    else "multi",
                    "targets": structured_targets,
                },
            },
        )

    if resolved_single not in TARGETS_BY_SOURCE[source_language]:
        supported = ", ".join(TARGETS_BY_SOURCE[source_language])
        return (
            400,
            {
                "status": "error",
                "summary": (
                    f"Không hỗ trợ chuyển từ {source_name} "
                    f"sang đích này. Các ngôn ngữ đích hỗ trợ: {supported}."
                ),
            },
        )

    try:
        converted = convert_between_languages(code, source_language, resolved_single)
    except ConversionError as exc:
        return 422, {"status": "error", "summary": str(exc)}

    target_name = TARGET_NAMES[resolved_single]
    return (
        200,
        {
            "status": "ok",
            "summary": f"Đã chuyển mã {source_name} sang {target_name}.",
            "output": {"code": converted, "language": resolved_single},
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
