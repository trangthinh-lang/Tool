"""Local adapters for a small, shared subset of common programming languages."""

from __future__ import annotations

import ast
import json
import re


class ConversionError(Exception):
    """Raised when source code is outside the portable subset."""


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

_NAME = r"[A-Za-z_]\w*"
_HEADER_PATTERNS = (
    re.compile(
        r"^(?:public\s+)?class\s+\w+(?:\s*:\s*[\w.]+)?\s*\{?(.*)$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:public\s+)?static\s+void\s+main\s*\([^)]*\)\s*\{?(.*)$",
        re.IGNORECASE,
    ),
    re.compile(r"^func\s+main\s*\(\)\s*\{?(.*)$"),
    re.compile(r"^(?:int|auto)\s+main\s*\([^)]*\)\s*\{?(.*)$"),
    re.compile(r"^fn\s+main\s*\(\)\s*\{?(.*)$"),
    re.compile(r"^fun\s+main\s*\(\)\s*\{?(.*)$"),
    re.compile(r"^function\s+main\s*\(\)\s*\{?(.*)$"),
)
_IGNORED_LINES = (
    re.compile(r"^package\s+\w+\s*;?$"),
    re.compile(r"^import\s+(?:[\w.*]+\s*;?|\"[^\"]+\"|[\w.]+)$"),
    re.compile(r"^#include\s+[<\"].+[>\"]$"),
    re.compile(r"^using\s+(?:namespace\s+)?[\w.]+;?$"),
    re.compile(r"^return\s+0\s*;?$"),
)


def convert_portable(source: str, source_language: str, target: str) -> str:
    if source_language not in SOURCE_LANGUAGES:
        raise ConversionError(f"Unsupported source language: {source_language}")
    if target not in PORTABLE_TARGETS:
        raise ConversionError(f"Unsupported portable target: {target}")
    if source_language == target:
        return source

    statements = (
        _parse_python(source)
        if source_language == "python"
        else _parse_other_language(source, source_language)
    )
    if not statements:
        raise ConversionError(
            "No supported statements found. The portable subset supports "
            "variable assignments, basic expressions, and print statements."
        )
    return _render(statements, target)


def _parse_python(source: str) -> list[tuple[str, str | None, ast.expr]]:
    try:
        module = ast.parse(source)
    except SyntaxError as exc:
        location = f" at line {exc.lineno}" if exc.lineno else ""
        raise ConversionError(f"Invalid Python syntax{location}: {exc.msg}") from exc

    statements: list[tuple[str, str | None, ast.expr]] = []
    for node in module.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                statements.append(("assign", target.id, node.value))
                continue
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.value is not None:
                statements.append(("assign", node.target.id, node.value))
                continue
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if (
                isinstance(call.func, ast.Name)
                and call.func.id == "print"
                and len(call.args) == 1
                and not call.keywords
            ):
                statements.append(("print", None, call.args[0]))
                continue
        _unsupported_source(
            node, "only simple assignments and print(expr) are supported"
        )
    return statements


def _parse_other_language(
    source: str, language: str
) -> list[tuple[str, str | None, ast.expr]]:
    statements: list[tuple[str, str | None, ast.expr]] = []
    for line_number, raw_line in enumerate(source.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        if language == "php" and line in ("<?php", "?>"):
            continue
        if language == "cpp" and line.startswith("#include"):
            continue

        line = _strip_comment(line, language)
        if not line:
            continue

        for _ in range(len(_HEADER_PATTERNS)):
            for pattern in _HEADER_PATTERNS:
                match = pattern.match(line)
                if match:
                    line = match.group(1).strip()
                    break
            else:
                break

        if not line or line in ("{", "}"):
            continue
        if line.startswith("}") and line[1:].strip() in ("", ";"):
            continue
        if any(pattern.fullmatch(line) for pattern in _IGNORED_LINES):
            continue
        if language == "go" and line.startswith("import ("):
            continue
        if language == "go" and line == ")":
            continue
        if language == "php" and line.startswith("<?"):
            line = line[2:].strip()

        line = line.lstrip("{").strip()
        if line.endswith("}"):
            line = line[:-1].strip()
        for item in _split_statements(line):
            item = item.strip()
            if not item:
                continue
            parsed = _parse_statement(item, language)
            if parsed is None:
                _unsupported_line(line_number, item)
            statements.append(parsed)

    return statements


def _strip_comment(line: str, language: str) -> str:
    quote = ""
    escaped = False
    for index, character in enumerate(line):
        if escaped:
            escaped = False
            continue
        if quote:
            if character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in ("'", '"', "`"):
            quote = character
            continue
        if line.startswith("//", index):
            return line[:index].strip()
        if character == "#" and language in ("php",):
            return line[:index].strip()
    return line.strip()


def _split_statements(line: str) -> list[str]:
    parts: list[str] = []
    start = 0
    quote = ""
    escaped = False
    depth = 0
    for index, character in enumerate(line):
        if escaped:
            escaped = False
            continue
        if quote:
            if character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in ("'", '"', "`"):
            quote = character
        elif character in "([":
            depth += 1
        elif character in ")]":
            depth = max(0, depth - 1)
        elif character == ";" and depth == 0:
            parts.append(line[start:index])
            start = index + 1
    parts.append(line[start:])
    return parts


def _parse_statement(
    statement: str, language: str
) -> tuple[str, str | None, ast.expr] | None:
    statement = statement.rstrip(";").strip()
    if not statement:
        return None

    if language == "cpp":
        match = re.fullmatch(r"std::cout\s*<<\s*(.+?)(?:\s*<<\s*std::endl)?", statement)
        if match:
            return ("print", None, _parse_expression(match.group(1), language))

    if language == "rust":
        match = re.fullmatch(r"println!\s*\((.*)\)", statement)
        if match:
            arguments = _split_arguments(match.group(1))
            if len(arguments) == 1:
                expression = arguments[0]
            elif len(arguments) == 2 and arguments[0].strip() == '"{}"':
                expression = arguments[1]
            else:
                raise ConversionError(
                    "Rust print formatting is outside the portable subset; "
                    'use println!("{}", value).'
                )
            return ("print", None, _parse_expression(expression, language))

    print_patterns = {
        "python": r"print\s*\((.*)\)",
        "js": r"console\.log\s*\((.*)\)",
        "ts": r"console\.log\s*\((.*)\)",
        "java": r"System\.out\.println\s*\((.*)\)",
        "csharp": r"Console\.WriteLine\s*\((.*)\)",
        "go": r"fmt\.Println\s*\((.*)\)",
        "php": r"echo\s+(.+)",
        "kotlin": r"println\s*\((.*)\)",
    }
    print_pattern = print_patterns.get(language)
    if print_pattern:
        match = re.fullmatch(print_pattern, statement)
        if match:
            return ("print", None, _parse_expression(match.group(1), language))

    patterns = (
        r"^(?:let|const|var|val)\s+(?:mut\s+)?("
        + _NAME
        + r")\s*(?::\s*[\w<>\[\]?|]+\s*)?=\s*(.+)$",
        r"^let\s+(?:mut\s+)?(" + _NAME + r")\s*=\s*(.+)$",
        r"^var\s+(" + _NAME + r")(?:\s+[\w<>\[\]?]+)?\s*=\s*(.+)$",
        r"^(" + _NAME + r")\s*:=\s*(.+)$",
        r"^\$(" + _NAME + r")\s*=\s*(.+)$",
        r"^(?:(?:const|static|final|readonly|public|private|protected)\s+)*(?:[\w:<>*&\[\]?]+\s+)+("
        + _NAME
        + r")\s*=\s*(.+)$",
        r"^(" + _NAME + r")\s*=\s*(?!=)(.+)$",
    )
    for index, pattern in enumerate(patterns):
        match = re.fullmatch(pattern, statement)
        if match:
            name, expression = match.groups()
            if index == 1 and language != "rust":
                continue
            if index == 2 and language != "go":
                continue
            if index == 3 and language != "go":
                continue
            if index == 4 and language != "php":
                continue
            if index == 5 and language not in ("java", "csharp", "cpp"):
                continue
            return ("assign", name, _parse_expression(expression, language))

    return None


def _split_arguments(arguments: str) -> list[str]:
    parts: list[str] = []
    start = 0
    quote = ""
    escaped = False
    depth = 0
    for index, character in enumerate(arguments):
        if escaped:
            escaped = False
            continue
        if quote:
            if character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in ("'", '"', "`"):
            quote = character
        elif character in "([":
            depth += 1
        elif character in ")]":
            depth = max(0, depth - 1)
        elif character == "," and depth == 0:
            parts.append(arguments[start:index].strip())
            start = index + 1
    parts.append(arguments[start:].strip())
    return parts


def _parse_expression(expression: str, language: str) -> ast.expr:
    if language in ("js", "ts") and _has_loose_equality(expression):
        raise ConversionError(
            "Use strict equality (=== or !==) in JavaScript/TypeScript source."
        )
    expression = _normalize_expression(expression.strip(), language)
    try:
        node = ast.parse(expression, mode="eval").body
    except SyntaxError as exc:
        raise ConversionError(
            f"Unsupported expression in {SOURCE_LANGUAGES[language]}: {expression}"
        ) from exc
    _validate_expression(node)
    return node


def _has_loose_equality(expression: str) -> bool:
    quote = ""
    escaped = False
    index = 0
    while index < len(expression):
        character = expression[index]
        if quote:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
            index += 1
            continue
        if character in ("'", '"', "`"):
            quote = character
            index += 1
            continue
        if expression.startswith(("===", "!=="), index):
            index += 3
            continue
        if expression.startswith(("==", "!="), index):
            return True
        index += 1
    return False


def _normalize_expression(expression: str, language: str) -> str:
    if language == "python":
        return expression
    result: list[str] = []
    index = 0
    quote = ""
    escaped = False
    literals = {
        "true": "True",
        "false": "False",
        "null": "None",
        "nil": "None",
        "nullptr": "None",
    }
    while index < len(expression):
        character = expression[index]
        if quote:
            result.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
            index += 1
            continue
        if character in ("'", '"', "`"):
            quote = character
            result.append(character)
            index += 1
            continue
        if language == "php" and character == "$":
            index += 1
            continue
        if expression.startswith("!==", index):
            result.append("!=")
            index += 3
            continue
        if expression.startswith("===", index):
            result.append("==")
            index += 3
            continue
        if expression.startswith("&&", index):
            result.append(" and ")
            index += 2
            continue
        if expression.startswith("||", index):
            result.append(" or ")
            index += 2
            continue
        if character == "!" and not expression.startswith("!=", index):
            result.append(" not ")
            index += 1
            continue
        if character.isalpha() or character == "_":
            end = index + 1
            while end < len(expression) and (
                expression[end].isalnum() or expression[end] == "_"
            ):
                end += 1
            word = expression[index:end]
            result.append(literals.get(word, word))
            index = end
            continue
        result.append(character)
        index += 1
    return "".join(result)


def _validate_expression(node: ast.expr) -> None:
    if isinstance(node, ast.Constant):
        if node.value is None or isinstance(node.value, (bool, int, float, str)):
            return
        raise ConversionError("Literal is outside the portable subset.")
    if isinstance(node, ast.Name):
        return
    if isinstance(node, ast.BinOp) and isinstance(
        node.op, (ast.Add, ast.Sub, ast.Mult)
    ):
        _validate_expression(node.left)
        _validate_expression(node.right)
        return
    if isinstance(node, ast.UnaryOp) and isinstance(
        node.op, (ast.UAdd, ast.USub, ast.Not)
    ):
        _validate_expression(node.operand)
        return
    if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
        for value in node.values:
            _validate_expression(value)
        return
    if isinstance(node, ast.Compare) and len(node.ops) == len(node.comparators) == 1:
        if isinstance(
            node.ops[0], (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)
        ):
            _validate_expression(node.left)
            _validate_expression(node.comparators[0])
            return
    raise ConversionError("Expression is outside the portable subset.")


def _render(statements: list[tuple[str, str | None, ast.expr]], target: str) -> str:
    body: list[str] = []
    declared: set[str] = set()
    variable_types: dict[str, str] = {}
    static_targets = {"ts", "java", "csharp", "go", "cpp", "rust", "kotlin"}
    for kind, name, expression in statements:
        _validate_expression(expression)
        unknown_names = {
            node.id
            for node in ast.walk(expression)
            if isinstance(node, ast.Name) and node.id not in declared
        }
        if unknown_names:
            names = ", ".join(sorted(unknown_names))
            raise ConversionError(f"Unknown variable(s) in portable subset: {names}.")
        expression_type = _infer_expression_type(expression, variable_types)
        if expression_type == "unknown" or (
            target in static_targets and expression_type == "null"
        ):
            raise ConversionError(
                f"Cannot infer a portable type for this expression in {SOURCE_LANGUAGES[target]}."
            )
        value = _render_expression(expression, target, variable_types)
        if kind == "print":
            body.append(_render_print(value, target))
            continue
        if name is None:
            raise ConversionError("Invalid portable assignment.")
        is_new = name not in declared
        if (
            target in static_targets
            and not is_new
            and variable_types.get(name) != expression_type
        ):
            raise ConversionError(
                f"Assignment changes the inferred type of '{name}', which is not "
                f"supported for {SOURCE_LANGUAGES[target]}."
            )
        body.append(_render_assignment(name, value, target, is_new, expression_type))
        declared.add(name)
        variable_types[name] = expression_type

    if target == "python":
        return "\n".join(body) + "\n"
    if target in ("js", "ts"):
        return "\n".join(body) + "\n"

    indented = "\n".join(f"    {line}" for line in body)
    if target == "java":
        return f"class Main {{\n    public static void main(String[] args) {{\n{indented}\n    }}\n}}\n"
    if target == "csharp":
        return f"using System;\nclass Program {{\n    static void Main() {{\n{indented}\n    }}\n}}\n"
    if target == "go":
        return f'package main\nimport "fmt"\nfunc main() {{\n{indented}\n}}\n'
    if target == "cpp":
        return f"#include <iostream>\n#include <string>\nint main() {{\n{indented}\n    return 0;\n}}\n"
    if target == "rust":
        return f"fn main() {{\n{indented}\n}}\n"
    if target == "php":
        return "<?php\n" + "\n".join(body) + "\n"
    if target == "kotlin":
        return f"fun main() {{\n{indented}\n}}\n"
    raise ConversionError(f"Unsupported portable target: {target}")


def _infer_expression_type(node: ast.expr, variable_types: dict[str, str]) -> str:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return "string"
        if isinstance(node.value, bool):
            return "bool"
        if isinstance(node.value, int):
            return "int"
        if isinstance(node.value, float):
            return "float"
        return "null"
    if isinstance(node, ast.Name):
        return variable_types.get(node.id, "unknown")
    if isinstance(node, ast.UnaryOp):
        return (
            "bool"
            if isinstance(node.op, ast.Not)
            else _infer_expression_type(node.operand, variable_types)
        )
    if isinstance(node, ast.BoolOp):
        return (
            "bool"
            if all(
                _infer_expression_type(value, variable_types) == "bool"
                for value in node.values
            )
            else "unknown"
        )
    if isinstance(node, ast.Compare):
        left = _infer_expression_type(node.left, variable_types)
        right = _infer_expression_type(node.comparators[0], variable_types)
        if left != right:
            return "unknown"
        if left == "string" and isinstance(
            node.ops[0], (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
        ):
            return "unknown"
        return "bool"
    if isinstance(node, ast.BinOp):
        left = _infer_expression_type(node.left, variable_types)
        right = _infer_expression_type(node.right, variable_types)
        if isinstance(node.op, ast.Add) and left == right == "string":
            return "string"
        if left in ("int", "float") and right in ("int", "float"):
            if "float" in (left, right):
                return "float"
            return "int"
    return "unknown"


def _render_assignment(
    name: str, value: str, target: str, is_new: bool, expression_type: str
) -> str:
    if target == "python":
        return f"{name} = {value}"
    if target in ("js", "ts"):
        declaration = "let " if is_new else ""
        return f"{declaration}{name} = {value};"
    if target in ("java", "csharp"):
        if value == "null" and is_new:
            raise ConversionError(
                f"Null assignment needs an explicit type in {SOURCE_LANGUAGES[target]}."
            )
        return f"var {name} = {value};" if is_new else f"{name} = {value};"
    if target == "go":
        if value == "nil" and is_new:
            raise ConversionError(
                "Go cannot infer a type from nil in the portable subset."
            )
        return f"{name} := {value}" if is_new else f"{name} = {value}"
    if target == "cpp":
        return f"auto {name} = {value};" if is_new else f"{name} = {value};"
    if target == "rust":
        if value == "None" and is_new:
            raise ConversionError(
                "Rust cannot infer the type of None in the portable subset."
            )
        if expression_type == "string":
            value = f"({value}).to_string()"
        return f"let mut {name} = {value};" if is_new else f"{name} = {value};"
    if target == "php":
        return f"${name} = {value};"
    if target == "kotlin":
        if value == "null" and is_new:
            raise ConversionError(
                "Kotlin cannot infer the type of null in the portable subset."
            )
        return f"var {name} = {value}" if is_new else f"{name} = {value}"
    raise ConversionError(f"Unsupported portable target: {target}")


def _render_print(value: str, target: str) -> str:
    formats = {
        "python": f"print({value})",
        "js": f"console.log({value});",
        "ts": f"console.log({value});",
        "java": f"System.out.println({value});",
        "csharp": f"Console.WriteLine({value});",
        "go": f"fmt.Println({value})",
        "cpp": f"std::cout << {value} << std::endl;",
        "rust": f'println!("{{}}", {value});',
        "php": f"echo {value};",
        "kotlin": f"println({value})",
    }
    return formats[target]


def _render_expression(
    node: ast.expr, target: str, variable_types: dict[str, str]
) -> str:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            literal = json.dumps(node.value, ensure_ascii=False)
            if target == "php":
                return "'" + node.value.replace("\\", "\\\\").replace("'", "\\'") + "'"
            return f"std::string({literal})" if target == "cpp" else literal
        if node.value is None:
            if target in ("java", "csharp", "go", "rust"):
                raise ConversionError(
                    f"Null values are outside the portable subset for {SOURCE_LANGUAGES[target]}."
                )
            nulls = {
                "python": "None",
                "js": "null",
                "ts": "null",
                "java": "null",
                "csharp": "null",
                "go": "nil",
                "cpp": "nullptr",
                "rust": "None",
                "php": "null",
                "kotlin": "null",
            }
            return nulls[target]
        if isinstance(node.value, bool):
            return str(node.value) if target == "python" else str(node.value).lower()
        return repr(node.value)
    if isinstance(node, ast.Name):
        return f"${node.id}" if target == "php" else node.id
    if isinstance(node, ast.BinOp):
        operators = {
            ast.Add: "+",
            ast.Sub: "-",
            ast.Mult: "*",
        }
        operator = operators[type(node.op)]
        if (
            isinstance(node.op, ast.Add)
            and _infer_expression_type(node, variable_types) == "string"
        ):
            if target == "php":
                operator = "."
            elif target == "rust":
                return (
                    f'format!("{{}}{{}}", '
                    f"{_render_expression(node.left, target, variable_types)}, "
                    f"{_render_expression(node.right, target, variable_types)})"
                )
        return (
            f"({_render_expression(node.left, target, variable_types)} "
            f"{operator} "
            f"{_render_expression(node.right, target, variable_types)})"
        )
    if isinstance(node, ast.UnaryOp):
        operand = _render_expression(node.operand, target, variable_types)
        if isinstance(node.op, ast.Not):
            operator = "not " if target == "python" else "!"
            return f"({operator}{operand})"
        operator = "+" if isinstance(node.op, ast.UAdd) else "-"
        return f"({operator}{operand})"
    if isinstance(node, ast.BoolOp):
        operator = (
            ("and" if isinstance(node.op, ast.And) else "or")
            if target == "python"
            else ("&&" if isinstance(node.op, ast.And) else "||")
        )
        return (
            "("
            + f" {operator} ".join(
                _render_expression(value, target, variable_types)
                for value in node.values
            )
            + ")"
        )
    if isinstance(node, ast.Compare):
        operators = {
            ast.Eq: (
                "=="
                if target == "python"
                else "===" if target in ("js", "ts") else "=="
            ),
            ast.NotEq: (
                "!="
                if target == "python"
                else "!==" if target in ("js", "ts") else "!="
            ),
            ast.Lt: "<",
            ast.LtE: "<=",
            ast.Gt: ">",
            ast.GtE: ">=",
        }
        left_type = _infer_expression_type(node.left, variable_types)
        right_type = _infer_expression_type(node.comparators[0], variable_types)
        if target == "java" and left_type == right_type == "string":
            left = _render_expression(node.left, target, variable_types)
            right = _render_expression(node.comparators[0], target, variable_types)
            if isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
                comparison = f"{left}.equals({right})"
                return (
                    f"(!{comparison})"
                    if isinstance(node.ops[0], ast.NotEq)
                    else comparison
                )
        if target == "php" and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            operator = "===" if isinstance(node.ops[0], ast.Eq) else "!=="
            return (
                f"({_render_expression(node.left, target, variable_types)} "
                f"{operator} "
                f"{_render_expression(node.comparators[0], target, variable_types)})"
            )
        return (
            f"({_render_expression(node.left, target, variable_types)} "
            f"{operators[type(node.ops[0])]} "
            f"{_render_expression(node.comparators[0], target, variable_types)})"
        )
    raise ConversionError("Expression is outside the portable subset.")


def _unsupported_source(node: ast.AST, feature: str) -> None:
    line = getattr(node, "lineno", None)
    location = f" at line {line}" if line else ""
    raise ConversionError(f"Unsupported Python syntax{location}: {feature}")


def _unsupported_line(line_number: int, statement: str) -> None:
    raise ConversionError(
        f"Unsupported statement at line {line_number}: {statement}. "
        "The portable subset supports variable assignments, basic expressions, "
        "and print statements."
    )
