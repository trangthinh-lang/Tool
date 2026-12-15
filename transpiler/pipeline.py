"""End-to-end deterministic transpilation pipeline (Many-to-N IR -> Languages & Assembly)."""

from __future__ import annotations

import copy
from typing import Iterable

from transpiler.analyzer import Analyzer
from transpiler.asm_codegen import AssemblyCodeGenerator
from transpiler.brace_frontend import BraceParser
from transpiler.codegen import CodeGenerator
from transpiler.errors import (
    ASSEMBLY_ALIASES,
    ASSEMBLY_ALL_TARGET,
    ASSEMBLY_TARGETS,
    ConversionError,
    PORTABLE_TARGETS,
    SOURCE_LANGUAGES,
)
from transpiler.ir import Program
from transpiler.python_frontend import PythonFrontend


def normalize_target(target: str) -> str:
    """Resolve friendly assembly aliases (e.g. 'asm' -> 'asm_x86_64')."""
    if not isinstance(target, str):
        return ""
    cleaned = target.strip().lower()
    return ASSEMBLY_ALIASES.get(cleaned, cleaned)


def _parse_source(source: str, source_language: str) -> Program:
    program = (
        PythonFrontend().parse(source)
        if source_language == "python"
        else BraceParser(source, source_language).parse()
    )
    if not program.classes and not program.functions and not program.statements:
        raise ConversionError("No supported statements found in source code.")
    return program


def _emit_from_program(
    program: Program, source_language: str, target: str
) -> str:
    analysis = Analyzer(program, source_language, target).analyze()
    if target in ASSEMBLY_TARGETS:
        return AssemblyCodeGenerator(
            program, analysis, target, source_language=source_language
        ).generate()
    return CodeGenerator(program, analysis, target).generate()


def convert_portable(source: str, source_language: str, target: str) -> str:
    if source_language not in SOURCE_LANGUAGES:
        raise ConversionError(f"Unsupported source language: {source_language}")
    resolved = normalize_target(target)
    if resolved not in PORTABLE_TARGETS:
        raise ConversionError(f"Unsupported portable target: {target}")
    if source_language == resolved:
        return source

    program = _parse_source(source, source_language)
    return _emit_from_program(program, source_language, resolved)


def convert_to_targets(
    source: str, source_language: str, targets: Iterable[str]
) -> dict[str, str]:
    """Compile one source program into N target languages/Assembly ISAs via one shared IR."""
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
            if resolved not in PORTABLE_TARGETS:
                raise ConversionError(f"Unsupported portable target: {raw}")
            if resolved not in expanded:
                expanded.append(resolved)

    if not expanded:
        raise ConversionError("At least one target language or assembly ISA is required.")

    program = _parse_source(source, source_language)
    outputs: dict[str, str] = {}
    for idx, tgt in enumerate(expanded):
        if tgt == source_language:
            outputs[tgt] = source
            continue
        # Deep-copy IR when emitting multiple targets because Analyzer may rewrite division nodes
        prog_copy = copy.deepcopy(program) if len(expanded) > 1 and idx < len(expanded) - 1 else program
        outputs[tgt] = _emit_from_program(prog_copy, source_language, tgt)
    return outputs
