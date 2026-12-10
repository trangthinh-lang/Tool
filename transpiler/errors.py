"""Exceptions and language registries for the local transpiler."""

from __future__ import annotations


class ConversionError(Exception):
    """Raised when source code cannot be deterministically converted."""


SOURCE_LANGUAGES = {
    "python": "Python",
    "js": "JavaScript",
    "ts": "TypeScript",
    "java": "Java",
    "csharp": "C#",
    "go": "Go",
    "cpp": "C++",
    "rust": "Rust",
    "php": "PHP",
    "kotlin": "Kotlin",
}
PORTABLE_TARGETS = tuple(SOURCE_LANGUAGES)
STATIC_TARGETS = frozenset({"ts", "java", "csharp", "go", "cpp", "rust", "kotlin"})
