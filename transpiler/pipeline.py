"""End-to-end deterministic transpilation pipeline."""

from __future__ import annotations

from transpiler.analyzer import Analyzer
from transpiler.brace_frontend import BraceParser
from transpiler.codegen import CodeGenerator
from transpiler.errors import (
    ConversionError,
    PORTABLE_TARGETS,
    SOURCE_LANGUAGES,
)
from transpiler.python_frontend import PythonFrontend


def convert_portable(source: str, source_language: str, target: str) -> str:
    if source_language not in SOURCE_LANGUAGES:
        raise ConversionError(f"Unsupported source language: {source_language}")
    if target not in PORTABLE_TARGETS:
        raise ConversionError(f"Unsupported portable target: {target}")
    if source_language == target:
        return source

    program = (
        PythonFrontend().parse(source)
        if source_language == "python"
        else BraceParser(source, source_language).parse()
    )

    if not program.classes and not program.functions and not program.statements:
        raise ConversionError(
            "No supported statements found in source code."
        )

    analysis = Analyzer(program, source_language, target).analyze()
    return CodeGenerator(program, analysis, target).generate()
