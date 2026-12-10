"""Multi-language tokenizer for brace-delimited source languages."""

from __future__ import annotations

from dataclasses import dataclass

from transpiler.errors import ConversionError


@dataclass(frozen=True)
class Token:
    kind: str  # IDENT, INT, FLOAT, STRING, TEMPLATE, OP, PUNC, NEWLINE, EOF
    value: str
    line: int


_MULTI_OPS = (
    "...",
    "===",
    "!==",
    "..=",
    "<<=",
    ">>=",
    "**=",
    "//=",
    "==",
    "!=",
    "<=",
    ">=",
    "&&",
    "||",
    "+=",
    "-=",
    "*=",
    "/=",
    "%=",
    "**",
    "//",
    "++",
    "--",
    ":=",
    "->",
    "=>",
    "::",
    "<<",
    ">>",
    "..",
    "??",
    "?.",
)

_SINGLE_OPS = set("+-*/%<>=!&|^~?:.")
_PUNCS = set("(){}[],;")


def tokenize(source: str, language: str) -> list[Token]:
    """Tokenize JS, TS, Java, C#, Go, C++, Rust, PHP, or Kotlin source code."""
    tokens: list[Token] = []
    n = len(source)
    i = 0
    line = 1

    while i < n:
        ch = source[i]

        # Line breaks (important for Go, JS/TS, Kotlin ASI)
        if ch == "\n":
            tokens.append(Token("NEWLINE", "\n", line))
            line += 1
            i += 1
            continue
        if ch in " \t\r":
            i += 1
            continue

        # PHP opening / closing tags
        if language == "php":
            if source.startswith("<?php", i):
                i += 5
                continue
            if source.startswith("<?", i):
                i += 2
                continue
            if source.startswith("?>", i):
                i += 2
                continue

        # C/C++ preprocessor directives (#include, #define, etc.)
        if language == "cpp" and ch == "#":
            while i < n and source[i] != "\n":
                i += 1
            continue

        # Rust / C# attributes like #[derive(...)]
        if language == "rust" and source.startswith("#[", i):
            depth = 0
            while i < n:
                if source[i] == "[":
                    depth += 1
                elif source[i] == "]":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                elif source[i] == "\n":
                    line += 1
                i += 1
            continue

        # Comments
        if source.startswith("//", i):
            while i < n and source[i] != "\n":
                i += 1
            continue
        if source.startswith("/*", i):
            i += 2
            while i < n and not source.startswith("*/", i):
                if source[i] == "\n":
                    line += 1
                i += 1
            if i >= n:
                raise ConversionError(f"Unterminated block comment at line {line}.")
            i += 2
            continue
        if language == "php" and ch == "#":
            while i < n and source[i] != "\n":
                i += 1
            continue

        # JS/TS Regex literals: /pattern/flags
        if language in ("js", "ts") and ch == "/" and _can_start_regex(tokens):
            start_line = line
            reg_res = _try_read_regex(source, i + 1)
            if reg_res is not None:
                pattern, flags, next_i = reg_res
                tokens.append(Token("REGEX", f"{pattern}\x00{flags}", start_line))
                i = next_i
                continue

        # C# interpolated strings $"..."
        if language == "csharp" and source.startswith('$"', i):
            i += 2
            start_line = line
            raw, i, line = _read_quoted(source, i, '"', line)
            tokens.append(Token("TEMPLATE_CS", raw, start_line))
            continue

        # String literals & JS/TS template strings
        if ch in ('"', "'", "`"):
            start_line = line
            quote = ch
            i += 1
            if quote == "`" and language in ("js", "ts"):
                raw, i, line = _read_quoted(source, i, quote, line)
                tokens.append(Token("TEMPLATE", raw, start_line))
                continue
            raw, i, line = _read_quoted(source, i, quote, line)
            decoded = _decode_escapes(raw)
            tokens.append(Token("STRING", decoded, start_line))
            continue

        # PHP variable $name
        if language == "php" and ch == "$":
            j = i + 1
            if j < n and (source[j].isalpha() or source[j] == "_"):
                while j < n and (source[j].isalnum() or source[j] == "_"):
                    j += 1
                tokens.append(Token("PHP_VAR", source[i + 1 : j], line))
                i = j
                continue

        # Numbers
        if ch.isdigit() or (ch == "." and i + 1 < n and source[i + 1].isdigit()):
            j = i
            is_float = False
            if source.startswith(("0x", "0X"), j):
                j += 2
                while j < n and (source[j] in "0123456789abcdefABCDEF_"):
                    j += 1
                raw = source[i:j].replace("_", "")
                tokens.append(Token("INT", str(int(raw, 16)), line))
                i = j
                continue
            while j < n and (source[j].isdigit() or source[j] == "_"):
                j += 1
            if j < n and source[j] == "." and not source.startswith("..", j):
                if j + 1 < n and source[j + 1].isdigit():
                    is_float = True
                    j += 1
                    while j < n and (source[j].isdigit() or source[j] == "_"):
                        j += 1
            if j < n and source[j] in "eE":
                is_float = True
                j += 1
                if j < n and source[j] in "+-":
                    j += 1
                while j < n and (source[j].isdigit() or source[j] == "_"):
                    j += 1
            # Consume numeric suffixes like 10L, 1.5f, 10i64, 10usize
            num_end = j
            while j < n and (source[j].isalnum() or source[j] == "_"):
                if source[j] in "fFdD":
                    is_float = True
                j += 1
            raw = source[i:num_end].replace("_", "")
            tokens.append(Token("FLOAT" if is_float else "INT", raw, line))
            i = j
            continue

        # Identifiers (and Rust macros like println! / vec!)
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] == "_"):
                j += 1
            word = source[i:j]
            if language == "rust" and j < n and source[j] == "!":
                word += "!"
                j += 1
            tokens.append(Token("IDENT", word, line))
            i = j
            continue

        # Multi-character operators
        matched_op = None
        for op in _MULTI_OPS:
            if source.startswith(op, i):
                matched_op = op
                break
        if matched_op is not None:
            tokens.append(Token("OP", matched_op, line))
            i += len(matched_op)
            continue

        # Single-character punctuation or operators
        if ch in _PUNCS:
            tokens.append(Token("PUNC", ch, line))
            i += 1
            continue
        if ch in _SINGLE_OPS:
            tokens.append(Token("OP", ch, line))
            i += 1
            continue

        # Annotations like @Override in Java / Kotlin
        if ch == "@":
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] == "_"):
                j += 1
            i = j
            continue

        raise ConversionError(
            f"Unexpected character {ch!r} at line {line} in {language} source."
        )

    tokens.append(Token("EOF", "", line))
    return tokens


def _read_quoted(source: str, i: int, quote: str, line: int) -> tuple[str, int, int]:
    n = len(source)
    chars: list[str] = []
    escaped = False
    while i < n:
        ch = source[i]
        if escaped:
            chars.append("\\")
            chars.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\":
            escaped = True
            i += 1
            continue
        if ch == quote:
            return "".join(chars), i + 1, line
        if ch == "\n":
            line += 1
        chars.append(ch)
        i += 1
    raise ConversionError(f"Unterminated string literal at line {line}.")


def _decode_escapes(raw: str) -> str:
    result: list[str] = []
    i = 0
    n = len(raw)
    escapes = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "\\": "\\",
        '"': '"',
        "'": "'",
        "`": "`",
        "0": "\0",
        "$": "$",
    }
    while i < n:
        if raw[i] == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in escapes:
                result.append(escapes[nxt])
                i += 2
                continue
        result.append(raw[i])
        i += 1
    return "".join(result)


def _can_start_regex(tokens: list[Token]) -> bool:
    for tok in reversed(tokens):
        if tok.kind == "NEWLINE":
            continue
        if tok.kind in ("INT", "FLOAT", "STRING", "TEMPLATE", "REGEX", "PHP_VAR"):
            return False
        if tok.kind == "PUNC" and tok.value in (")", "]"):
            return False
        if tok.kind == "OP" and tok.value in ("++", "--"):
            return False
        if tok.kind == "IDENT":
            return tok.value in (
                "return",
                "throw",
                "case",
                "in",
                "of",
                "typeof",
                "await",
                "new",
                "else",
            )
        return True
    return True


def _try_read_regex(source: str, i: int) -> tuple[str, str, int] | None:
    n = len(source)
    start = i
    in_class = False
    escaped = False
    while i < n:
        ch = source[i]
        if ch == "\n":
            return None
        if escaped:
            escaped = False
            i += 1
            continue
        if ch == "\\":
            escaped = True
            i += 1
            continue
        if ch == "[":
            in_class = True
            i += 1
            continue
        if ch == "]":
            in_class = False
            i += 1
            continue
        if ch == "/" and not in_class:
            pattern = source[start:i]
            i += 1
            flag_start = i
            while i < n and source[i].isalpha():
                i += 1
            flags = source[flag_start:i]
            return pattern, flags, i
        i += 1
    return None

