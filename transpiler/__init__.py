"""Deterministic multi-language & Many-to-N Assembly transpiler package (no AI)."""

from transpiler.errors import (
    ASSEMBLY_ALIASES,
    ASSEMBLY_ALL_TARGET,
    ASSEMBLY_TARGETS,
    ConversionError,
)
from transpiler.pipeline import (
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
