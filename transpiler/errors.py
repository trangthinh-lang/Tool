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
ASSEMBLY_TARGETS = {
    "asm_mips": "Assembly (MIPS32 — MARS/SPIM)",
    "asm_x86_64": "Assembly (x86-64 NASM)",
    "asm_arm64": "Assembly (ARM64 / AArch64)",
    "asm_riscv64": "Assembly (RISC-V 64)",
    "asm_x86": "Assembly (x86 32-bit NASM)",
}
ASSEMBLY_ALL_TARGET = "asm_all"
ASSEMBLY_ALIASES = {
    "asm": "asm_x86_64",
    "assembly": "asm_x86_64",
    "mips": "asm_mips",
    "mips32": "asm_mips",
    "mars": "asm_mips",
    "spim": "asm_mips",
    "x86_64": "asm_x86_64",
    "x64": "asm_x86_64",
    "nasm": "asm_x86_64",
    "arm64": "asm_arm64",
    "aarch64": "asm_arm64",
    "riscv": "asm_riscv64",
    "riscv64": "asm_riscv64",
    "x86": "asm_x86",
    "ia32": "asm_x86",
}
PORTABLE_TARGETS = tuple(SOURCE_LANGUAGES) + tuple(ASSEMBLY_TARGETS)
STATIC_TARGETS = frozenset({"ts", "java", "csharp", "go", "cpp", "rust", "kotlin"})
