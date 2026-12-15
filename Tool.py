"""Convert Python and a portable subset of common programming languages."""

from __future__ import annotations

import argparse
import ast
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import sys
from pathlib import Path
from typing import Iterable

from portable import (
    ASSEMBLY_ALL_TARGET,
    ASSEMBLY_TARGETS,
    ConversionError,
    PORTABLE_TARGETS,
    SOURCE_LANGUAGES,
    convert_portable,
    convert_to_targets,
    normalize_target,
)


PY2MANY_LANGUAGES = {
    "cpp": "C++",
    "rust": "Rust",
    "go": "Go",
    "julia": "Julia",
    "kotlin": "Kotlin",
    "nim": "Nim",
    "dart": "Dart",
    "dlang": "D",
    "vlang": "V",
    "lean": "Lean",
    "mojo": "Mojo",
    "zig": "Zig",
    "smt": "SMT",
}
TARGET_NAMES = {"js": "JavaScript", **PY2MANY_LANGUAGES}
TARGET_NAMES.update(
    {
        "python": "Python",
        "ts": "TypeScript",
        "java": "Java",
        "csharp": "C#",
        "php": "PHP",
        **ASSEMBLY_TARGETS,
        ASSEMBLY_ALL_TARGET: "Assembly (All 5 ISAs — MIPS32 / x86-64 / ARM64 / RISC-V / x86)",
    }
)
SUPPORTED_TARGETS = tuple(TARGET_NAMES)
SUPPORTED_SOURCE_LANGUAGES = tuple(SOURCE_LANGUAGES)
_COMMON_TARGETS = PORTABLE_TARGETS + (ASSEMBLY_ALL_TARGET,)
TARGETS_BY_SOURCE = {
    source: SUPPORTED_TARGETS if source == "python" else _COMMON_TARGETS
    for source in SUPPORTED_SOURCE_LANGUAGES
}


class Converter:
    """Deterministic Python-to-target converter backed by the local IR transpiler."""

    def __init__(self, target: str) -> None:
        self.target = target

    def convert(self, source: str) -> str:
        return convert_portable(source, "python", self.target)


def convert_code(source: str, target: str) -> str:
    if target == "js":
        return Converter(target).convert(source)
    if target not in PY2MANY_LANGUAGES:
        raise ConversionError(f"Unsupported target language: {target}")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        location = f"line {exc.lineno}: " if exc.lineno else ""
        raise ConversionError(f"Invalid Python syntax ({location}{exc.msg})") from exc

    original_source = source
    py2many_error: str | None = None
    try:
        guarded = _add_main_guard_for_trailing_statements(source, tree)
        from py2many.cli import _transpile
        from py2many.registry import ALL_SETTINGS

        arguments = argparse.Namespace(
            comment_unsupported=False,
            extension=False,
            force=False,
            ignore_formatter_errors=True,
            indent=4,
            llm=False,
            llm_model="",
            no_prologue=False,
            outdir=None,
            project=True,
            strict=True,
            suffix=None,
            typpete=False,
            version=False,
        )
        filename = Path("input.py")
        settings = ALL_SETTINGS[target](arguments)
        diagnostics = StringIO()
        # Avoid py2many's external formatter binaries, which are not present on Vercel.
        with redirect_stdout(diagnostics), redirect_stderr(diagnostics):
            outputs, successful = _transpile([filename], [guarded], settings, arguments)
        if filename in successful:
            return outputs[0]
        py2many_error = (
            diagnostics.getvalue().strip()
            or f"py2many could not convert the source to {PY2MANY_LANGUAGES[target]}"
        )
    except ImportError:
        py2many_error = (
            "py2many is not installed; install dependencies from requirements.txt"
        )
    except ConversionError as exc:
        py2many_error = str(exc)

    # Deterministic local IR transpiler fallback when py2many cannot handle the source
    if target in PORTABLE_TARGETS:
        try:
            return convert_portable(original_source, "python", target)
        except ConversionError:
            pass

    raise ConversionError(
        py2many_error
        or f"py2many could not convert the source to {PY2MANY_LANGUAGES[target]}"
    )


def convert_between_languages(
    source: str, source_language: str, target: str
) -> str:
    if source_language not in SOURCE_LANGUAGES:
        raise ConversionError(f"Unsupported source language: {source_language}")
    resolved = normalize_target(target)
    if resolved not in TARGETS_BY_SOURCE[source_language]:
        supported = ", ".join(TARGETS_BY_SOURCE[source_language])
        raise ConversionError(
            f"Unsupported target for {SOURCE_LANGUAGES[source_language]}. "
            f"Supported targets: {supported}."
        )
    if resolved == ASSEMBLY_ALL_TARGET:
        multi = convert_to_targets(source, source_language, (ASSEMBLY_ALL_TARGET,))
        return "\n\n".join(multi[key].rstrip() for key in ASSEMBLY_TARGETS if key in multi) + "\n"
    # Fast path: use the zero-overhead local IR transpiler first for all primary + Assembly targets
    if resolved in PORTABLE_TARGETS:
        try:
            return convert_portable(source, source_language, resolved)
        except ConversionError:
            if source_language == "python" and resolved in PY2MANY_LANGUAGES:
                return convert_code(source, resolved)
            raise
    if source_language == "python" and resolved in PY2MANY_LANGUAGES:
        return convert_code(source, resolved)
    return convert_portable(source, source_language, resolved)


def convert_between_languages_multi(
    source: str, source_language: str, targets: Iterable[str]
) -> dict[str, str]:
    """Convert one source program into N target languages/Assembly ISAs (Many-to-N)."""
    if source_language not in SOURCE_LANGUAGES:
        raise ConversionError(f"Unsupported source language: {source_language}")

    expanded: list[str] = []
    for raw in targets:
        resolved = normalize_target(raw)
        if resolved == ASSEMBLY_ALL_TARGET:
            for asm_key in ASSEMBLY_TARGETS:
                if asm_key not in expanded:
                    expanded.append(asm_key)
        else:
            if resolved not in TARGETS_BY_SOURCE[source_language]:
                supported = ", ".join(TARGETS_BY_SOURCE[source_language])
                raise ConversionError(
                    f"Unsupported target '{raw}' for {SOURCE_LANGUAGES[source_language]}. "
                    f"Supported targets: {supported}."
                )
            if resolved not in expanded:
                expanded.append(resolved)

    if not expanded:
        raise ConversionError("At least one target language or assembly ISA is required.")

    # Use single-pass IR compilation when all targets are portable / Assembly
    if all(t in PORTABLE_TARGETS for t in expanded):
        return convert_to_targets(source, source_language, expanded)

    return {
        t: convert_between_languages(source, source_language, t) for t in expanded
    }


def format_python_code(source: str) -> str:
    try:
        import black
    except ImportError as exc:
        raise ConversionError(
            "Black is not installed; install dependencies from requirements.txt"
        ) from exc

    try:
        return black.format_str(source, mode=black.FileMode())
    except black.InvalidInput as exc:
        raise ConversionError(f"Invalid Python syntax: {exc}") from exc


def _add_main_guard_for_trailing_statements(source: str, tree: ast.Module) -> str:
    if any(_is_main_guard(node) for node in tree.body if isinstance(node, ast.If)):
        return source

    declaration_types = (
        ast.Import,
        ast.ImportFrom,
        ast.FunctionDef,
        ast.AsyncFunctionDef,
        ast.ClassDef,
        ast.Assign,
        ast.AnnAssign,
    )
    preserved = [
        index
        for index, node in enumerate(tree.body)
        if isinstance(node, declaration_types)
        or (
            index == 0
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
    ]
    last_declaration = max(preserved, default=-1)
    trailing = tree.body[last_declaration + 1 :]
    executable_types = (
        ast.Expr,
        ast.AugAssign,
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.With,
        ast.AsyncWith,
        ast.Try,
        ast.Assert,
        ast.Raise,
        ast.Delete,
        ast.Match,
    )
    if any(
        isinstance(node, executable_types)
        for node in tree.body[: last_declaration + 1]
    ):
        raise ConversionError(
            "Move executable statements after imports, assignments and function definitions, "
            "or wrap them in `if __name__ == \"__main__\":`."
        )
    if not trailing:
        return source
    if any(not isinstance(node, executable_types) for node in trailing):
        return source

    kept_segments = [
        ast.get_source_segment(source, node)
        for node in tree.body[: last_declaration + 1]
    ]
    trailing_segments = [ast.get_source_segment(source, node) for node in trailing]
    if any(segment is None for segment in (*kept_segments, *trailing_segments)):
        return source

    kept_source = "\n\n".join(segment for segment in kept_segments if segment)
    body = "\n\n".join(segment for segment in trailing_segments if segment)
    indented_body = "\n".join(
        "    " + line if line else "" for line in body.splitlines()
    )
    main_guard = f'if __name__ == "__main__":\n{indented_body}'
    return "\n\n".join(part for part in (kept_source, main_guard) if part)


def _is_main_guard(node: ast.If) -> bool:
    return (
        isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__"
        and len(node.test.ops) == 1
        and isinstance(node.test.ops[0], ast.Eq)
        and len(node.test.comparators) == 1
        and isinstance(node.test.comparators[0], ast.Constant)
        and node.test.comparators[0].value == "__main__"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert source code to a supported target language."
    )
    parser.add_argument("input", type=Path, help="source file to convert")
    parser.add_argument(
        "-s",
        "--source",
        choices=SUPPORTED_SOURCE_LANGUAGES,
        default="python",
        help="input language (default: python)",
    )
    parser.add_argument(
        "-t",
        "--target",
        choices=SUPPORTED_TARGETS,
        required=True,
        help="output language",
    )
    parser.add_argument("-o", "--output", type=Path, help="write output to this file")
    args = parser.parse_args()

    try:
        source = args.input.read_text(encoding="utf-8")
        converted = convert_between_languages(source, args.source, args.target)
        if args.output:
            args.output.write_text(converted, encoding="utf-8")
        else:
            sys.stdout.write(converted)
    except (OSError, ConversionError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())