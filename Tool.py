"""A small offline Python-to-C++/JavaScript source converter.

Supported syntax is intentionally limited; unsupported constructs raise an
error instead of silently producing misleading output.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Iterable


class ConversionError(Exception):
    """Raised when Python syntax is outside the converter's supported subset."""


class Converter:
    def __init__(self, target: str) -> None:
        self.target = target
        self.indent_level = 0
        self.scopes: list[set[str]] = [set()]

    def convert(self, source: str) -> str:
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            location = f"line {exc.lineno}: " if exc.lineno else ""
            raise ConversionError(f"Invalid Python syntax ({location}{exc.msg})") from exc

        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
        statements = [node for node in tree.body if not isinstance(node, ast.FunctionDef)]
        if self.target == "cpp":
            output = ["#include <cmath>", "#include <iostream>", "#include <string>", ""]
            output.extend(self._function(node) for node in functions)
            output.extend(["int main() {"])
            self.indent_level = 1
            self.scopes = [set()]
            output.extend(self._statements(statements))
            output.extend(["    return 0;", "}"])
            return "\n".join(output) + "\n"

        output = [self._function(node) for node in functions]
        self.indent_level = 0
        self.scopes = [set()]
        output.extend(self._statements(statements))
        return "\n".join(output) + ("\n" if output else "")

    def _function(self, node: ast.FunctionDef) -> str:
        if node.decorator_list:
            self._unsupported(node, "function decorators")
        if node.returns or any(arg.annotation for arg in node.args.args):
            self._unsupported(node, "function type annotations")
        if node.args.posonlyargs or node.args.vararg or node.args.kwarg or node.args.kwonlyargs:
            self._unsupported(node, "advanced function parameters")
        if node.args.defaults:
            self._unsupported(node, "default parameter values")

        params = [arg.arg for arg in node.args.args]
        self.indent_level = 0
        self.scopes.append(set(params))
        if self.target == "cpp":
            signature = f"auto {node.name}({', '.join('auto ' + name for name in params)}) {{"
        else:
            signature = f"function {node.name}({', '.join(params)}) {{"

        body = self._statements(node.body)
        if not body:
            body = [self._indent() + ("return;" if self.target == "js" else "")]
        self.scopes.pop()
        result = "\n".join([signature, *body, "}"])
        self.scopes = [set()]
        return result

    def _statements(self, statements: Iterable[ast.stmt]) -> list[str]:
        statement_list = list(statements)
        if self.target == "cpp":
            self._validate_cpp_block_scopes(statement_list)
        output: list[str] = []
        for node in statement_list:
            output.extend(self._statement(node))
        return output

    def _validate_cpp_block_scopes(self, statements: list[ast.stmt]) -> None:
        known = set().union(*self.scopes)
        for index, node in enumerate(statements):
            if isinstance(node, ast.Assign):
                known.update(
                    target.id for target in node.targets if isinstance(target, ast.Name)
                )
                continue
            if not isinstance(node, (ast.If, ast.While, ast.For)):
                continue
            unavailable = self._assigned_names(node).difference(known)
            for later in statements[index + 1 :]:
                used = {
                    child.id
                    for child in ast.walk(later)
                    if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load)
                }
                if isinstance(later, ast.AugAssign) and isinstance(later.target, ast.Name):
                    used.add(later.target.id)
                leaked = unavailable.intersection(used)
                if leaked:
                    names = ", ".join(sorted(leaked))
                    raise ConversionError(
                        f"Variable(s) {names} assigned inside a block cannot be used after it in C++ output"
                    )
                if isinstance(later, ast.Assign):
                    unavailable.difference_update(
                        target.id for target in later.targets if isinstance(target, ast.Name)
                    )
                elif isinstance(later, ast.AugAssign) and isinstance(later.target, ast.Name):
                    unavailable.discard(later.target.id)

    @staticmethod
    def _assigned_names(node: ast.AST) -> set[str]:
        return {
            child.id
            for child in ast.walk(node)
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store)
        }

    def _statement(self, node: ast.stmt) -> list[str]:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return []
        if isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                self._unsupported(node, "assignments other than a single variable")
            name = node.targets[0].id
            value = self._expression(node.value)
            in_scope = any(name in scope for scope in self.scopes)
            if self.target == "js" and not in_scope:
                self.scopes[-1].add(name)
                return [self._line(f"var {name} = {value};")]
            if self.target == "cpp" and not in_scope:
                self.scopes[-1].add(name)
                return [self._line(f"auto {name} = {value};")]
            return [self._line(f"{name} = {value};")]
        if isinstance(node, ast.AugAssign):
            if not isinstance(node.target, ast.Name):
                self._unsupported(node, "augmented assignment to non-variable targets")
            name = node.target.id
            operator = self._operator(node.op)
            return [self._line(f"{name} {operator}= {self._expression(node.value)};")]
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            return [self._line(self._call_statement(node.value))]
        if isinstance(node, ast.Return):
            value = "" if node.value is None else " " + self._expression(node.value)
            return [self._line(f"return{value};")]
        if isinstance(node, ast.If):
            condition = self._expression(node.test)
            output = [self._line(f"if ({condition}) {{")]
            self.indent_level += 1
            self.scopes.append(set())
            output.extend(self._statements(node.body))
            self.scopes.pop()
            self.indent_level -= 1
            if node.orelse:
                output.append(self._line("} else {"))
                self.indent_level += 1
                self.scopes.append(set())
                output.extend(self._statements(node.orelse))
                self.scopes.pop()
                self.indent_level -= 1
            output.append(self._line("}"))
            return output
        if isinstance(node, ast.While):
            if node.orelse:
                self._unsupported(node, "while-else")
            output = [self._line(f"while ({self._expression(node.test)}) {{")]
            self.indent_level += 1
            self.scopes.append(set())
            output.extend(self._statements(node.body))
            self.scopes.pop()
            self.indent_level -= 1
            output.append(self._line("}"))
            return output
        if isinstance(node, ast.For):
            if node.orelse:
                self._unsupported(node, "for-else")
            if not isinstance(node.target, ast.Name) or not isinstance(node.iter, ast.Call):
                self._unsupported(node, "for loops other than range()")
            if not isinstance(node.iter.func, ast.Name) or node.iter.func.id != "range" or node.iter.keywords:
                self._unsupported(node, "for loops other than range()")
            args = node.iter.args
            if not 1 <= len(args) <= 3:
                self._unsupported(node, "range() with one to three arguments")
            if len(args) == 1:
                start, stop, step = "0", self._expression(args[0]), "1"
            else:
                start, stop = self._expression(args[0]), self._expression(args[1])
                step = str(self._range_step(args[2])) if len(args) == 3 else "1"
            step_value = self._range_step(args[2]) if len(args) == 3 else 1
            negative_step = step_value < 0
            if step_value == 0:
                raise ConversionError(f"range() step cannot be zero at line {node.lineno}")
            comparison = ">" if negative_step else "<"
            var = node.target.id
            if self.target == "cpp":
                declaration = "" if any(var in scope for scope in self.scopes) else "auto "
                header = f"for ({declaration}{var} = {start}; {var} {comparison} {stop}; {var} += {step}) {{"
            else:
                header = f"for (var {var} = {start}; {var} {comparison} {stop}; {var} += {step}) {{"
            output = [self._line(header)]
            self.indent_level += 1
            self.scopes.append({var})
            output.extend(self._statements(node.body))
            self.scopes.pop()
            self.indent_level -= 1
            output.append(self._line("}"))
            return output
        if isinstance(node, ast.Pass):
            return [self._line(";")] if self.target == "cpp" else [self._line(";")]
        self._unsupported(node, type(node).__name__)

    def _expression(self, node: ast.expr) -> str:
        if isinstance(node, ast.Constant):
            if node.value is None:
                return "nullptr" if self.target == "cpp" else "null"
            if isinstance(node.value, bool):
                return ("true" if node.value else "false")
            if isinstance(node.value, (int, float)):
                return repr(node.value)
            if isinstance(node.value, str):
                literal = json.dumps(node.value, ensure_ascii=False)
                return f"std::string({literal})" if self.target == "cpp" else literal
            self._unsupported(node, "this constant type")
        if isinstance(node, ast.Name):
            if node.id == "True":
                return "true"
            if node.id == "False":
                return "false"
            if node.id == "None":
                return "nullptr" if self.target == "cpp" else "null"
            return node.id
        if isinstance(node, ast.BinOp):
            left, right = self._expression(node.left), self._expression(node.right)
            if isinstance(node.op, ast.Pow):
                return f"std::pow({left}, {right})" if self.target == "cpp" else f"Math.pow({left}, {right})"
            if isinstance(node.op, ast.FloorDiv):
                return f"std::floor(static_cast<double>({left}) / ({right}))" if self.target == "cpp" else f"Math.floor({left} / {right})"
            if isinstance(node.op, ast.Div):
                return f"(static_cast<double>({left}) / ({right}))" if self.target == "cpp" else f"({left} / {right})"
            if isinstance(node.op, ast.Mod):
                if self.target == "cpp":
                    return f"({left} - std::floor(static_cast<double>({left}) / ({right})) * ({right}))"
                return f"({left} - Math.floor({left} / ({right})) * ({right}))"
            return f"({left} {self._operator(node.op)} {right})"
        if isinstance(node, ast.UnaryOp):
            operator = "!" if isinstance(node.op, ast.Not) else self._operator(node.op)
            return f"({operator}{self._expression(node.operand)})"
        if isinstance(node, ast.BoolOp):
            operator = "&&" if isinstance(node.op, ast.And) else "||"
            return "(" + f" {operator} ".join(self._expression(value) for value in node.values) + ")"
        if isinstance(node, ast.Compare):
            if len(node.ops) != 1:
                self._unsupported(node, "chained comparisons")
            left, right = self._expression(node.left), self._expression(node.comparators[0])
            if isinstance(node.ops[0], ast.Is):
                operator = "==" if self.target == "cpp" else "==="
            elif isinstance(node.ops[0], ast.IsNot):
                operator = "!=" if self.target == "cpp" else "!=="
            elif isinstance(node.ops[0], ast.Eq) and self.target == "js":
                operator = "==="
            elif isinstance(node.ops[0], ast.NotEq) and self.target == "js":
                operator = "!=="
            else:
                operator = self._operator(node.ops[0])
            return f"({left} {operator} {right})"
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "print":
                self._unsupported(node, "print() used as an expression")
            if node.keywords:
                self._unsupported(node, "keyword arguments")
            function = self._expression(node.func)
            args = ", ".join(self._expression(arg) for arg in node.args)
            return f"{function}({args})"
        self._unsupported(node, type(node).__name__)

    def _call_statement(self, node: ast.Call) -> str:
        if not isinstance(node.func, ast.Name) or node.func.id != "print":
            return self._expression(node) + ";"
        if node.keywords:
            self._unsupported(node, "print() keyword arguments")
        args = [self._expression(arg) for arg in node.args]
        if self.target == "js":
            return f"console.log({', '.join(args)});"
        if not args:
            return 'std::cout << "\\n";'
        return "std::cout << " + ' << " " << '.join(args) + ' << "\\n";'

    def _operator(self, operator: ast.operator | ast.unaryop | ast.cmpop) -> str:
        operators = {
            ast.Add: "+",
            ast.Sub: "-",
            ast.Mult: "*",
            ast.Div: "/",
            ast.Mod: "%",
            ast.BitAnd: "&",
            ast.BitOr: "|",
            ast.USub: "-",
            ast.UAdd: "+",
            ast.Eq: "==",
            ast.NotEq: "!=",
            ast.Lt: "<",
            ast.LtE: "<=",
            ast.Gt: ">",
            ast.GtE: ">=",
        }
        for operator_type, result in operators.items():
            if isinstance(operator, operator_type):
                return result
        raise ConversionError(f"Unsupported operator: {type(operator).__name__}")

    @staticmethod
    def _range_step(node: ast.expr) -> int:
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return node.value
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and isinstance(node.operand.value, int)
            and not isinstance(node.operand.value, bool)
        ):
            return -node.operand.value
        raise ConversionError("range() step must be an integer literal")

    def _line(self, text: str) -> str:
        return self._indent() + text

    def _indent(self) -> str:
        return "    " * self.indent_level

    @staticmethod
    def _unsupported(node: ast.AST, feature: str) -> None:
        line = getattr(node, "lineno", None)
        location = f" at line {line}" if line else ""
        raise ConversionError(f"Unsupported Python syntax{location}: {feature}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert a supported subset of Python code to C++ or JavaScript."
    )
    parser.add_argument("input", type=Path, help="Python source file to convert")
    parser.add_argument(
        "-t",
        "--target",
        choices=("cpp", "js"),
        required=True,
        help="output language: cpp or js",
    )
    parser.add_argument("-o", "--output", type=Path, help="write output to this file")
    args = parser.parse_args()

    try:
        source = args.input.read_text(encoding="utf-8")
        converted = Converter(args.target).convert(source)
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