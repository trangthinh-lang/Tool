"""Local deterministic transpiler facade for 10 programming languages + N Assembly ISAs (no AI)."""

from __future__ import annotations

from transpiler import (
    ASSEMBLY_ALIASES,
    ASSEMBLY_ALL_TARGET,
    ASSEMBLY_TARGETS,
    ConversionError,
    PORTABLE_TARGETS,
    SOURCE_LANGUAGES,
    convert_portable,
    convert_to_targets,
    normalize_target,
)

__all__ = [
    "ASSEMBLY_ALIASES",
    "ASSEMBLY_ALL_TARGET",
    "ASSEMBLY_TARGETS",
    "ConversionError",
    "PORTABLE_TARGETS",
    "SOURCE_LANGUAGES",
    "convert_portable",
    "convert_to_targets",
    "normalize_target",
]
