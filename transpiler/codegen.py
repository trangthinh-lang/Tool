"""Code generator for all 10 target languages from analyzed IR."""

from __future__ import annotations

import json
import keyword

from transpiler.analyzer import AnalysisResult
from transpiler.errors import ConversionError, SOURCE_LANGUAGES, STATIC_TARGETS
from transpiler.ir import (
    BOOL_TYPE,
    FLOAT_TYPE,
    INT_TYPE,
    NULL_TYPE,
    STRING_TYPE,
    UNKNOWN_TYPE,
    VOID_TYPE,
    Assign,
    AssertStmt,
    Attr,
    AugAssign,
    Await,
    BinOp,
    BoolOp,
    Break,
    Call,
    ClassDef,
    ClassType,
    Compare,
    Continue,
    DeleteStmt,
    DestructureList,
    DestructureObj,
    DoWhile,
    EnumDef,
    Expr,
    ExprStmt,
    FieldDef,
    ForCStyle,
    ForEach,
    ForRange,
    FuncDef,
    IRType,
    If,
    ImportStmt,
    Index,
    InstanceOf,
    InterpolatedString,
    Lambda,
    ListLit,
    ListType,
    Literal,
    MapLit,
    MapType,
    MethodCall,
    NewObj,
    NullishCoalesce,
    Param,
    Pass,
    Print,
    Program,
    ReadInput,
    RegexLit,
    Return,
    SetLit,
    Slice,
    Spread,
    Stmt,
    SuperCall,
    Switch,
    Ternary,
    Throw,
    TryCatch,
    TypeOf,
    UnaryOp,
    Var,
    VarDecl,
    While,
    WithStmt,
)


class CodeGenerator:
    def __init__(self, program: Program, analysis: AnalysisResult, target: str) -> None:
        self.program = program
        self.analysis = analysis
        self.target = target
        self.indent = 0
        self.scopes: list[set[str]] = [set()]
        self._tmp_counter = 0
        self._py_extra_imports: set[str] = set()
        self._py_hoisted_defs: list[str] = []
        self._current_class: str | None = None
        self._current_return_type: IRType = UNKNOWN_TYPE

    def _next_tmp(self, prefix: str = "_tmp") -> str:
        self._tmp_counter += 1
        return f"{prefix}_{self._tmp_counter}"

    def _ind(self, extra: int = 0) -> str:
        return "    " * (self.indent + extra)

    def _is_declared(self, name: str) -> bool:
        return any(name in sc for sc in self.scopes)

    def _declare(self, name: str) -> None:
        self.scopes[-1].add(name)

    def _expr_type(self, expr: Expr) -> IRType:
        return self.analysis.expr_types.get(id(expr), UNKNOWN_TYPE)

    # ------------------------------------------------------------------
    # Top-level Program Rendering
    # ------------------------------------------------------------------

    def generate(self) -> str:
        if self.target == "python":
            return self._gen_python_program()
        if self.target in ("js", "ts"):
            return self._gen_js_ts_program()
        if self.target == "php":
            return self._gen_php_program()
        if self.target == "java":
            return self._gen_java_program()
        if self.target == "csharp":
            return self._gen_csharp_program()
        if self.target == "go":
            return self._gen_go_program()
        if self.target == "cpp":
            return self._gen_cpp_program()
        if self.target == "rust":
            return self._gen_rust_program()
        if self.target == "kotlin":
            return self._gen_kotlin_program()
        raise ConversionError(f"Unsupported portable target: {self.target}")

    def _gen_python_program(self) -> str:
        parts: list[str] = []
        for en in self.program.enums:
            parts.append(self._render_enum(en))
        for cls in self.program.classes:
            parts.append(self._render_class(cls))
        for fn in self.program.functions:
            parts.append(self._render_function(fn))
        self.indent = 0
        self.scopes = [set()]
        stmt_lines = self._render_stmts(self.program.statements)
        if stmt_lines:
            parts.append("\n".join(stmt_lines))

        header: list[str] = []
        for imp in sorted(self._py_extra_imports):
            header.append(imp)
        if header:
            return "\n".join(header) + "\n\n" + "\n\n".join(parts) + "\n"
        return "\n\n".join(parts) + ("\n" if parts else "")

    def _gen_js_ts_program(self) -> str:
        parts: list[str] = []
        for en in self.program.enums:
            parts.append(self._render_enum(en))
        for cls in self.program.classes:
            parts.append(self._render_class(cls))
        for fn in self.program.functions:
            parts.append(self._render_function(fn))
        self.indent = 0
        self.scopes = [set()]
        stmt_lines = self._render_stmts(self.program.statements)
        if stmt_lines:
            parts.append("\n".join(stmt_lines))
        return "\n\n".join(parts) + ("\n" if parts else "")

    def _gen_php_program(self) -> str:
        parts: list[str] = ["<?php"]
        for en in self.program.enums:
            parts.append(self._render_enum(en))
        for cls in self.program.classes:
            parts.append(self._render_class(cls))
        for fn in self.program.functions:
            parts.append(self._render_function(fn))
        self.indent = 0
        self.scopes = [set()]
        stmt_lines = self._render_stmts(self.program.statements)
        if stmt_lines:
            parts.append("\n".join(stmt_lines))
        return "\n".join(parts) + "\n"

    def _gen_java_program(self) -> str:
        imports: list[str] = []
        if self.analysis.uses_list or self.analysis.uses_map or self.analysis.uses_sort or self.analysis.uses_input:
            imports.append("import java.util.*;")

        out: list[str] = list(imports)
        for en in self.program.enums:
            out.append(self._render_enum(en))
        for cls in self.program.classes:
            out.append(self._render_class(cls))

        main_lines: list[str] = ["class Main {"]
        self.indent = 1
        for fn in self.program.functions:
            main_lines.append(self._render_function(fn))
        main_lines.append("    public static void main(String[] args) {")
        if self.analysis.uses_input:
            main_lines.append("        Scanner _sc = new Scanner(System.in);")
        self.indent = 2
        self.scopes = [set()]
        main_lines.extend(self._render_stmts(self.program.statements))
        main_lines.append("    }")
        main_lines.append("}")
        out.append("\n".join(main_lines))
        return "\n".join(out) + "\n"

    def _gen_csharp_program(self) -> str:
        usings = ["using System;"]
        if self.analysis.uses_list or self.analysis.uses_map:
            usings.append("using System.Collections.Generic;")
            usings.append("using System.Linq;")

        out: list[str] = list(usings)
        for cls in self.program.classes:
            out.append(self._render_class(cls))

        prog_lines: list[str] = ["class Program {"]
        self.indent = 1
        for fn in self.program.functions:
            prog_lines.append(self._render_function(fn))
        prog_lines.append("    static void Main() {")
        self.indent = 2
        self.scopes = [set()]
        prog_lines.extend(self._render_stmts(self.program.statements))
        prog_lines.append("    }")
        prog_lines.append("}")
        out.append("\n".join(prog_lines))
        return "\n".join(out) + "\n"

    def _gen_go_program(self) -> str:
        body_parts: list[str] = []
        for cls in self.program.classes:
            body_parts.append(self._render_class(cls))
        for fn in self.program.functions:
            body_parts.append(self._render_function(fn))

        self.indent = 1
        self.scopes = [set()]
        main_stmts = self._render_stmts(self.program.statements)
        main_block = "func main() {\n" + "\n".join(main_stmts) + "\n}"
        body_parts.append(main_block)

        joined = "\n\n".join(body_parts)
        imports: list[str] = []
        if "fmt." in joined:
            imports.append('"fmt"')
        if "math." in joined:
            imports.append('"math"')
        if "strings." in joined:
            imports.append('"strings"')
        if "strconv." in joined:
            imports.append('"strconv"')
        if "sort." in joined:
            imports.append('"sort"')

        header = ["package main"]
        if len(imports) == 1:
            header.append(f"import {imports[0]}")
        elif len(imports) > 1:
            header.append("import (\n" + "\n".join(f"    {imp}" for imp in imports) + "\n)")
        return "\n".join(header) + "\n" + joined + "\n"

    def _gen_cpp_program(self) -> str:
        body_parts: list[str] = []
        for cls in self.program.classes:
            body_parts.append(self._render_class(cls))
        for fn in self.program.functions:
            body_parts.append(self._render_function(fn))

        self.indent = 1
        self.scopes = [set()]
        main_stmts = self._render_stmts(self.program.statements)
        main_block = (
            "int main() {\n"
            + ("\n".join(main_stmts) + "\n" if main_stmts else "")
            + "    return 0;\n}"
        )
        body_parts.append(main_block)

        joined = "\n\n".join(body_parts)
        includes = ["#include <iostream>", "#include <string>"]
        helpers: list[str] = []
        if self.analysis.uses_list or "std::vector" in joined:
            includes.append("#include <vector>")
        if self.analysis.uses_map or "std::unordered_map" in joined:
            includes.append("#include <unordered_map>")
        if self.analysis.uses_math or "std::pow" in joined or "std::floor" in joined or "std::sqrt" in joined or "std::abs" in joined or "std::ceil" in joined or "std::round" in joined:
            includes.append("#include <cmath>")
        if self.analysis.uses_sort or "std::min" in joined or "std::max" in joined or "std::sort" in joined or "std::reverse" in joined or "std::find" in joined or "_str_upper" in joined or "_str_lower" in joined:
            includes.append("#include <algorithm>")
        if "_str_upper" in joined or "_str_lower" in joined or "_str_trim" in joined:
            includes.append("#include <cctype>")
        if self.analysis.uses_exceptions or "std::runtime_error" in joined:
            includes.append("#include <stdexcept>")
        if "_str_upper" in joined:
            helpers.append(
                "static std::string _str_upper(std::string s) {\n"
                "    for (auto& c : s) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));\n"
                "    return s;\n}"
            )
        if "_str_lower" in joined:
            helpers.append(
                "static std::string _str_lower(std::string s) {\n"
                "    for (auto& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));\n"
                "    return s;\n}"
            )
        if "_str_trim" in joined:
            helpers.append(
                "static std::string _str_trim(const std::string& s) {\n"
                "    size_t a = 0, b = s.size();\n"
                "    while (a < b && std::isspace(static_cast<unsigned char>(s[a]))) ++a;\n"
                "    while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) --b;\n"
                "    return s.substr(a, b - a);\n}"
            )
        if helpers:
            return "\n".join(includes) + "\n\n" + "\n\n".join(helpers) + "\n\n" + joined + "\n"
        return "\n".join(includes) + "\n" + joined + "\n"

    def _gen_rust_program(self) -> str:
        body_parts: list[str] = []
        for cls in self.program.classes:
            body_parts.append(self._render_class(cls))
        for fn in self.program.functions:
            body_parts.append(self._render_function(fn))

        self.indent = 1
        self.scopes = [set()]
        main_stmts = self._render_stmts(self.program.statements)
        main_block = "fn main() {\n" + "\n".join(main_stmts) + "\n}"
        body_parts.append(main_block)

        joined = "\n\n".join(body_parts)
        header: list[str] = []
        if "HashMap" in joined:
            header.append("use std::collections::HashMap;")
        if header:
            return "\n".join(header) + "\n\n" + joined + "\n"
        return joined + "\n"

    def _gen_kotlin_program(self) -> str:
        parts: list[str] = []
        for cls in self.program.classes:
            parts.append(self._render_class(cls))
        for fn in self.program.functions:
            parts.append(self._render_function(fn))

        self.indent = 1
        self.scopes = [set()]
        main_stmts = self._render_stmts(self.program.statements)
        main_block = "fun main() {\n" + "\n".join(main_stmts) + "\n}"
        parts.append(main_block)
        return "\n\n".join(parts) + "\n"

    # ------------------------------------------------------------------
    # Type Rendering
    # ------------------------------------------------------------------

    def _render_type(self, t: IRType, for_return: bool = False) -> str:
        if t == UNKNOWN_TYPE:
            if for_return:
                return {
                    "ts": "any",
                    "java": "Object",
                    "csharp": "dynamic",
                    "go": "any",
                    "cpp": "auto",
                    "rust": "i64",
                    "kotlin": "Any",
                }.get(self.target, "any")
            return {
                "ts": "any",
                "java": "Object",
                "csharp": "dynamic",
                "go": "any",
                "cpp": "auto",
                "rust": "i64",
                "kotlin": "Any",
            }.get(self.target, "any")

        if t == VOID_TYPE:
            return {
                "ts": "void",
                "java": "void",
                "csharp": "void",
                "go": "",
                "cpp": "void",
                "rust": "()",
                "kotlin": "Unit",
            }.get(self.target, "void")

        if t == INT_TYPE:
            return {
                "ts": "number",
                "java": "int",
                "csharp": "int",
                "go": "int",
                "cpp": "int",
                "rust": "i64",
                "kotlin": "Int",
            }.get(self.target, "int")

        if t == FLOAT_TYPE:
            return {
                "ts": "number",
                "java": "double",
                "csharp": "double",
                "go": "float64",
                "cpp": "double",
                "rust": "f64",
                "kotlin": "Double",
            }.get(self.target, "double")

        if t == STRING_TYPE:
            return {
                "ts": "string",
                "java": "String",
                "csharp": "string",
                "go": "string",
                "cpp": "std::string",
                "rust": "String",
                "kotlin": "String",
            }.get(self.target, "string")

        if t == BOOL_TYPE:
            return {
                "ts": "boolean",
                "java": "boolean",
                "csharp": "bool",
                "go": "bool",
                "cpp": "bool",
                "rust": "bool",
                "kotlin": "Boolean",
            }.get(self.target, "bool")

        if isinstance(t, ListType):
            elem = self._render_boxed_type(t.element) if self.target == "java" else self._render_type(t.element)
            return {
                "ts": f"{self._render_type(t.element)}[]",
                "java": f"ArrayList<{elem}>",
                "csharp": f"List<{elem}>",
                "go": f"[]{elem}",
                "cpp": f"std::vector<{elem}>",
                "rust": f"Vec<{elem}>",
                "kotlin": f"MutableList<{elem}>",
            }.get(self.target, "list")

        if isinstance(t, MapType):
            k = self._render_boxed_type(t.key) if self.target == "java" else self._render_type(t.key)
            v = self._render_boxed_type(t.value) if self.target == "java" else self._render_type(t.value)
            return {
                "ts": f"Record<{k}, {v}>",
                "java": f"HashMap<{k}, {v}>",
                "csharp": f"Dictionary<{k}, {v}>",
                "go": f"map[{k}]{v}",
                "cpp": f"std::unordered_map<{k}, {v}>",
                "rust": f"HashMap<{k}, {v}>",
                "kotlin": f"MutableMap<{k}, {v}>",
            }.get(self.target, "map")

        if isinstance(t, ClassType):
            return f"*{t.name}" if self.target == "go" else t.name

        return "any"

    def _render_boxed_type(self, t: IRType) -> str:
        if t == INT_TYPE:
            return "Integer"
        if t == FLOAT_TYPE:
            return "Double"
        if t == BOOL_TYPE:
            return "Boolean"
        return self._render_type(t)

    def _default_zero_value(self, t: IRType) -> str:
        if t == INT_TYPE:
            return "0"
        if t == FLOAT_TYPE:
            return "0.0"
        if t == BOOL_TYPE:
            return "False" if self.target == "python" else "false"
        if t == STRING_TYPE:
            if self.target == "cpp":
                return 'std::string("")'
            if self.target == "rust":
                return 'String::new()'
            if self.target == "php":
                return "''"
            return '""'
        if isinstance(t, ListType):
            return self._render_list_literal(ListLit([]), t)
        if isinstance(t, MapType):
            return self._render_map_literal(MapLit([]), t)
        return "None" if self.target == "python" else ("nil" if self.target == "go" else "null")

    # ------------------------------------------------------------------
    # Enums & Classes
    # ------------------------------------------------------------------

    def _render_enum(self, en: EnumDef) -> str:
        if self.target == "python":
            lines = [f"class {en.name}:"]
            for idx, (m_name, val) in enumerate(en.members):
                v = self._render_expr(val) if val is not None else str(idx)
                lines.append(f"    {m_name} = {v}")
            if len(lines) == 1:
                lines.append("    pass")
            return "\n".join(lines)
        if self.target == "js":
            lines = [f"const {en.name} = {{"]
            for idx, (m_name, val) in enumerate(en.members):
                v = self._render_expr(val) if val is not None else str(idx)
                lines.append(f"    {m_name}: {v},")
            lines.append("};")
            return "\n".join(lines)
        if self.target == "ts":
            lines = [f"enum {en.name} {{"]
            for m_name, val in en.members:
                v = f" = {self._render_expr(val)}" if val is not None else ""
                lines.append(f"    {m_name}{v},")
            lines.append("}")
            return "\n".join(lines)
        if self.target == "php":
            lines = [f"class {en.name} {{"]
            for idx, (m_name, val) in enumerate(en.members):
                v = self._render_expr(val) if val is not None else str(idx)
                lines.append(f"    public const {m_name} = {v};")
            lines.append("}")
            return "\n".join(lines)
        if self.target == "go":
            lines = ["const ("]
            for idx, (m_name, val) in enumerate(en.members):
                v = self._render_expr(val) if val is not None else str(idx)
                lines.append(f"    {en.name}_{m_name} = {v}")
            lines.append(")")
            return "\n".join(lines)
        if self.target == "cpp":
            lines = [f"namespace {en.name} {{"]
            for idx, (m_name, val) in enumerate(en.members):
                v = self._render_expr(val) if val is not None else str(idx)
                lines.append(f"    const auto {m_name} = {v};")
            lines.append("}")
            return "\n".join(lines)
        # Java / C# / Rust / Kotlin
        lines = [f"enum {en.name} {{"]
        for m_name, _val in en.members:
            lines.append(f"    {m_name},")
        lines.append("}")
        return "\n".join(lines)

    def _render_class(self, cls: ClassDef) -> str:
        prev_class = self._current_class
        self._current_class = cls.name
        fmap = self.analysis.class_field_types.get(cls.name, {})
        try:
            if self.target == "python":
                base_hdr = f"({cls.base})" if cls.base else ""
                lines = [f"class {cls.name}{base_hdr}:"]
                self.indent = 1
                if cls.constructor is not None:
                    lines.append(self._render_function(cls.constructor, is_method=True, class_name=cls.name))
                elif cls.fields:
                    params = ", ".join(["self"] + [f.name for f in cls.fields])
                    lines.append(f"    def __init__({params}):")
                    for f in cls.fields:
                        lines.append(f"        self.{f.name} = {f.name}")
                for m in cls.methods:
                    lines.append(self._render_function(m, is_method=True, class_name=cls.name))
                if len(lines) == 1:
                    lines.append("    pass")
                self.indent = 0
                return "\n".join(lines)

            if self.target in ("js", "ts"):
                ext = f" extends {cls.base}" if cls.base else ""
                lines = [f"class {cls.name}{ext} {{"]
                self.indent = 1
                if self.target == "ts":
                    for f in cls.fields:
                        ft = fmap.get(f.name, UNKNOWN_TYPE)
                        lines.append(f"    {f.name}: {self._render_type(ft)};")
                if cls.constructor is not None:
                    lines.append(self._render_function(cls.constructor, is_method=True, class_name=cls.name))
                elif cls.fields:
                    p_str = ", ".join(
                        f"{f.name}: {self._render_type(fmap.get(f.name, UNKNOWN_TYPE))}"
                        if self.target == "ts"
                        else f.name
                        for f in cls.fields
                    )
                    lines.append(f"    constructor({p_str}) {{")
                    for f in cls.fields:
                        lines.append(f"        this.{f.name} = {f.name};")
                    lines.append("    }")
                for m in cls.methods:
                    lines.append(self._render_function(m, is_method=True, class_name=cls.name))
                lines.append("}")
                self.indent = 0
                return "\n".join(lines)

            if self.target == "php":
                ext = f" extends {cls.base}" if cls.base else ""
                lines = [f"class {cls.name}{ext} {{"]
                self.indent = 1
                for f in cls.fields:
                    lines.append(f"    public ${f.name};")
                if cls.constructor is not None:
                    lines.append(self._render_function(cls.constructor, is_method=True, class_name=cls.name))
                elif cls.fields:
                    p_str = ", ".join(f"${f.name}" for f in cls.fields)
                    lines.append(f"    public function __construct({p_str}) {{")
                    for f in cls.fields:
                        lines.append(f"        $this->{f.name} = ${f.name};")
                    lines.append("    }")
                for m in cls.methods:
                    lines.append(self._render_function(m, is_method=True, class_name=cls.name))
                lines.append("}")
                self.indent = 0
                return "\n".join(lines)

            if self.target in ("java", "csharp"):
                ext = (f" extends {cls.base}" if self.target == "java" else f" : {cls.base}") if cls.base else ""
                lines = [f"class {cls.name}{ext} {{"]
                self.indent = 1
                for f in cls.fields:
                    ft = fmap.get(f.name, UNKNOWN_TYPE)
                    lines.append(f"    public {self._render_type(ft)} {f.name};")
                if cls.constructor is not None:
                    lines.append(self._render_function(cls.constructor, is_method=True, class_name=cls.name))
                elif cls.fields:
                    p_str = ", ".join(
                        f"{self._render_type(fmap.get(f.name, UNKNOWN_TYPE))} {f.name}"
                        for f in cls.fields
                    )
                    lines.append(f"    public {cls.name}({p_str}) {{")
                    for f in cls.fields:
                        lines.append(f"        this.{f.name} = {f.name};")
                    lines.append("    }")
                for m in cls.methods:
                    lines.append(self._render_function(m, is_method=True, class_name=cls.name))
                lines.append("}")
                self.indent = 0
                return "\n".join(lines)

            if self.target == "cpp":
                ext = f" : public {cls.base}" if cls.base else ""
                lines = [f"class {cls.name}{ext} {{", "public:"]
                self.indent = 1
                for f in cls.fields:
                    ft = fmap.get(f.name, UNKNOWN_TYPE)
                    lines.append(f"    {self._render_type(ft)} {f.name};")
                if cls.constructor is not None:
                    lines.append(self._render_function(cls.constructor, is_method=True, class_name=cls.name))
                elif cls.fields:
                    p_str = ", ".join(
                        f"{self._render_type(fmap.get(f.name, UNKNOWN_TYPE))} {f.name}"
                        for f in cls.fields
                    )
                    lines.append(f"    {cls.name}({p_str}) {{")
                    for f in cls.fields:
                        lines.append(f"        this->{f.name} = {f.name};")
                    lines.append("    }")
                for m in cls.methods:
                    lines.append(self._render_function(m, is_method=True, class_name=cls.name))
                lines.append("};")
                self.indent = 0
                return "\n".join(lines)

            if self.target == "go":
                lines = [f"type {cls.name} struct {{"]
                if cls.base:
                    lines.append(f"    {cls.base}")
                for f in cls.fields:
                    ft = fmap.get(f.name, UNKNOWN_TYPE)
                    lines.append(f"    {f.name} {self._render_type(ft)}")
                lines.append("}")
                # Constructor function New<Name>
                if cls.constructor is not None:
                    c_params = self.analysis.method_param_types.get((cls.name, "__init__"), [])
                    p_str = ", ".join(
                        f"{p.name} {self._render_type(c_params[i] if i < len(c_params) else UNKNOWN_TYPE)}"
                        for i, p in enumerate(cls.constructor.params)
                    )
                    lines.append(f"\nfunc New{cls.name}({p_str}) *{cls.name} {{")
                    lines.append(f"    self := &{cls.name}{{}}")
                    self.indent = 1
                    self.scopes = [{"self", *(p.name for p in cls.constructor.params)}]
                    lines.extend(self._render_stmts(cls.constructor.body))
                    lines.append("    return self")
                    lines.append("}")
                elif cls.fields:
                    p_str = ", ".join(
                        f"{f.name} {self._render_type(fmap.get(f.name, UNKNOWN_TYPE))}"
                        for f in cls.fields
                    )
                    inits = ", ".join(f"{f.name}: {f.name}" for f in cls.fields)
                    lines.append(f"\nfunc New{cls.name}({p_str}) *{cls.name} {{")
                    lines.append(f"    return &{cls.name}{{{inits}}}")
                    lines.append("}")
                for m in cls.methods:
                    lines.append("")
                    lines.append(self._render_function(m, is_method=True, class_name=cls.name))
                self.indent = 0
                return "\n".join(lines)

            if self.target == "rust":
                lines = [f"struct {cls.name} {{"]
                for f in cls.fields:
                    ft = fmap.get(f.name, UNKNOWN_TYPE)
                    lines.append(f"    {f.name}: {self._render_type(ft)},")
                lines.append("}")
                lines.append(f"\nimpl {cls.name} {{")
                self.indent = 1
                if cls.constructor is not None:
                    c_params = self.analysis.method_param_types.get((cls.name, "__init__"), [])
                    p_str = ", ".join(
                        f"{p.name}: {self._render_type(c_params[i] if i < len(c_params) else UNKNOWN_TYPE)}"
                        for i, p in enumerate(cls.constructor.params)
                    )
                    lines.append(f"    fn new({p_str}) -> Self {{")
                    inits = ", ".join(
                        f"{f.name}: {self._default_zero_value(fmap.get(f.name, UNKNOWN_TYPE))}"
                        for f in cls.fields
                    )
                    lines.append(f"        let mut this = Self {{ {inits} }};")
                    self.indent = 2
                    self.scopes = [{"self", *(p.name for p in cls.constructor.params)}]
                    body_lines = self._render_stmts(cls.constructor.body)
                    lines.extend(line.replace("self.", "this.") for line in body_lines)
                    lines.append("        this")
                    lines.append("    }")
                    self.indent = 1
                elif cls.fields:
                    p_str = ", ".join(
                        f"{f.name}: {self._render_type(fmap.get(f.name, UNKNOWN_TYPE))}"
                        for f in cls.fields
                    )
                    inits = ", ".join(f"{f.name}" for f in cls.fields)
                    lines.append(f"    fn new({p_str}) -> Self {{")
                    lines.append(f"        Self {{ {inits} }}")
                    lines.append("    }")
                for m in cls.methods:
                    lines.append(self._render_function(m, is_method=True, class_name=cls.name))
                lines.append("}")
                self.indent = 0
                return "\n".join(lines)

            if self.target == "kotlin":
                ext = f" : {cls.base}()" if cls.base else ""
                lines = [f"open class {cls.name}{ext} {{"]
                self.indent = 1
                for f in cls.fields:
                    ft = fmap.get(f.name, UNKNOWN_TYPE)
                    lines.append(f"    var {f.name}: {self._render_type(ft)} = {self._default_zero_value(ft)}")
                if cls.constructor is not None:
                    lines.append(self._render_function(cls.constructor, is_method=True, class_name=cls.name))
                elif cls.fields:
                    p_str = ", ".join(
                        f"{f.name}: {self._render_type(fmap.get(f.name, UNKNOWN_TYPE))}"
                        for f in cls.fields
                    )
                    lines.append(f"    constructor({p_str}) {{")
                    for f in cls.fields:
                        lines.append(f"        this.{f.name} = {f.name}")
                    lines.append("    }")
                for m in cls.methods:
                    lines.append(self._render_function(m, is_method=True, class_name=cls.name))
                lines.append("}")
                self.indent = 0
                return "\n".join(lines)
        finally:
            self._current_class = prev_class
        return ""

    # ------------------------------------------------------------------
    # Functions & Methods
    # ------------------------------------------------------------------

    def _render_function(
        self, fn: FuncDef, is_method: bool = False, class_name: str | None = None
    ) -> str:
        if is_method and class_name:
            param_types = self.analysis.method_param_types.get((class_name, fn.name), [])
            ret_type = self.analysis.method_return_types.get((class_name, fn.name), VOID_TYPE)
        else:
            param_types = self.analysis.func_param_types.get(fn.name, [])
            ret_type = self.analysis.func_return_types.get(fn.name, VOID_TYPE)

        def p_type(idx: int) -> IRType:
            return param_types[idx] if idx < len(param_types) else UNKNOWN_TYPE

        ind = self._ind()
        saved_scopes = self.scopes
        saved_ret = self._current_return_type
        self._current_return_type = ret_type
        self.scopes = [{*(p.name for p in fn.params), "self"}]

        try:
            if self.target == "python":
                async_kw = "async " if fn.is_async else ""
                p_list = (["self"] if is_method else []) + [
                    f"*{p.name}"
                    if p.is_rest
                    else (f"{p.name}={self._render_expr(p.default)}" if p.default is not None else p.name)
                    for p in fn.params
                ]
                header = f"{ind}{async_kw}def {fn.name}({', '.join(p_list)}):"
                self.indent += 1
                body_lines = self._render_stmts(fn.body) or [f"{self._ind()}pass"]
                self.indent -= 1
                return "\n".join([header, *body_lines])

            if self.target == "js":
                async_kw = "async " if fn.is_async else ""
                p_list = [
                    f"...{p.name}"
                    if p.is_rest
                    else (f"{p.name} = {self._render_expr(p.default)}" if p.default is not None else p.name)
                    for p in fn.params
                ]
                if is_method:
                    m_name = "constructor" if fn.name == "__init__" else fn.name
                    header = f"{ind}{async_kw}{m_name}({', '.join(p_list)}) {{"
                else:
                    header = f"{ind}{async_kw}function {fn.name}({', '.join(p_list)}) {{"
                self.indent += 1
                body_lines = self._render_stmts(fn.body)
                self.indent -= 1
                return "\n".join([header, *body_lines, f"{ind}}}"])

            if self.target == "ts":
                async_kw = "async " if fn.is_async else ""
                p_list = []
                for i, p in enumerate(fn.params):
                    ts_t = self._render_type(p_type(i))
                    entry = f"{p.name}: {ts_t}"
                    if p.default is not None:
                        entry += f" = {self._render_expr(p.default)}"
                    p_list.append(entry)
                ret_str = f"Promise<{self._render_type(ret_type, for_return=True)}>" if fn.is_async else self._render_type(ret_type, for_return=True)
                if is_method:
                    if fn.name == "__init__":
                        header = f"{ind}constructor({', '.join(p_list)}) {{"
                    else:
                        header = f"{ind}{async_kw}{fn.name}({', '.join(p_list)}): {ret_str} {{"
                else:
                    header = f"{ind}{async_kw}function {fn.name}({', '.join(p_list)}): {ret_str} {{"
                self.indent += 1
                body_lines = self._render_stmts(fn.body)
                self.indent -= 1
                return "\n".join([header, *body_lines, f"{ind}}}"])

            if self.target == "php":
                p_list = [
                    f"${p.name} = {self._render_expr(p.default)}" if p.default is not None else f"${p.name}"
                    for p in fn.params
                ]
                if is_method:
                    m_name = "__construct" if fn.name == "__init__" else fn.name
                    header = f"{ind}public function {m_name}({', '.join(p_list)}) {{"
                else:
                    header = f"{ind}function {fn.name}({', '.join(p_list)}) {{"
                self.indent += 1
                body_lines = self._render_stmts(fn.body)
                self.indent -= 1
                return "\n".join([header, *body_lines, f"{ind}}}"])

            if self.target in ("java", "csharp"):
                p_list = [
                    f"{self._render_type(p_type(i))} {p.name}"
                    + (f" = {self._render_expr(p.default)}" if (p.default is not None and self.target == "csharp") else "")
                    for i, p in enumerate(fn.params)
                ]
                if is_method and fn.name == "__init__" and class_name:
                    header = f"{ind}public {class_name}({', '.join(p_list)}) {{"
                elif is_method:
                    header = f"{ind}public {self._render_type(ret_type, for_return=True)} {fn.name}({', '.join(p_list)}) {{"
                else:
                    header = f"{ind}static {self._render_type(ret_type, for_return=True)} {fn.name}({', '.join(p_list)}) {{"
                self.indent += 1
                body_lines = self._render_stmts(fn.body)
                self.indent -= 1
                return "\n".join([header, *body_lines, f"{ind}}}"])

            if self.target == "cpp":
                p_list = [
                    f"{self._render_type(p_type(i))} {p.name}"
                    + (f" = {self._render_expr(p.default)}" if p.default is not None else "")
                    for i, p in enumerate(fn.params)
                ]
                if is_method and fn.name == "__init__" and class_name:
                    header = f"{ind}{class_name}({', '.join(p_list)}) {{"
                else:
                    header = f"{ind}{self._render_type(ret_type, for_return=True)} {fn.name}({', '.join(p_list)}) {{"
                self.indent += 1
                body_lines = self._render_stmts(fn.body)
                self.indent -= 1
                return "\n".join([header, *body_lines, f"{ind}}}"])

            if self.target == "go":
                p_list = [f"{p.name} {self._render_type(p_type(i))}" for i, p in enumerate(fn.params)]
                ret_s = self._render_type(ret_type, for_return=True)
                ret_part = f" {ret_s}" if ret_s else ""
                if is_method and class_name:
                    header = f"func (self *{class_name}) {fn.name}({', '.join(p_list)}){ret_part} {{"
                else:
                    header = f"func {fn.name}({', '.join(p_list)}){ret_part} {{"
                self.indent = 1
                body_lines = self._render_stmts(fn.body)
                self.indent = 0
                return "\n".join([header, *body_lines, "}"])

            if self.target == "rust":
                p_list = (["&mut self"] if is_method else []) + [
                    f"{p.name}: {self._render_type(p_type(i))}" for i, p in enumerate(fn.params)
                ]
                ret_s = self._render_type(ret_type, for_return=True)
                ret_part = f" -> {ret_s}" if ret_s != "()" else ""
                header = f"{ind}fn {fn.name}({', '.join(p_list)}){ret_part} {{"
                self.indent += 1
                body_lines = self._render_stmts(fn.body)
                self.indent -= 1
                return "\n".join([header, *body_lines, f"{ind}}}"])

            if self.target == "kotlin":
                p_list = [
                    f"{p.name}: {self._render_type(p_type(i))}"
                    + (f" = {self._render_expr(p.default)}" if p.default is not None else "")
                    for i, p in enumerate(fn.params)
                ]
                if is_method and fn.name == "__init__":
                    header = f"{ind}constructor({', '.join(p_list)}) {{"
                else:
                    ret_s = self._render_type(ret_type, for_return=True)
                    ret_part = f": {ret_s}" if ret_s != "Unit" else ""
                    header = f"{ind}fun {fn.name}({', '.join(p_list)}){ret_part} {{"
                self.indent += 1
                body_lines = self._render_stmts(fn.body)
                self.indent -= 1
                return "\n".join([header, *body_lines, f"{ind}}}"])
        finally:
            self.scopes = saved_scopes
            self._current_return_type = saved_ret
        return ""

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _render_stmts(self, stmts: list[Stmt]) -> list[str]:
        out: list[str] = []
        for stmt in stmts:
            # Emit hoisted declarations for block-scoped targets
            if self.target not in ("python", "php") and id(stmt) in self.analysis.hoisted_before:
                for h_name, h_type in self.analysis.hoisted_before[id(stmt)]:
                    if not self._is_declared(h_name):
                        self._declare(h_name)
                        out.append(self._render_hoisted_decl(h_name, h_type))
            saved_hoisted = self._py_hoisted_defs
            self._py_hoisted_defs = []
            lines = self._render_stmt(stmt)
            hoisted = self._py_hoisted_defs
            self._py_hoisted_defs = saved_hoisted
            if hoisted:
                out.extend(hoisted)
            out.extend(lines)
        return out

    def _render_hoisted_decl(self, name: str, t: IRType) -> str:
        ind = self._ind()
        z = self._default_zero_value(t)
        if self.target == "js":
            if isinstance(t, (ListType, MapType)):
                return f"{ind}let {name} = {z};"
            return f"{ind}let {name};"
        if self.target == "ts":
            return f"{ind}let {name}: {self._render_type(t)} = {z};"
        if self.target in ("java", "csharp", "cpp"):
            return f"{ind}{self._render_type(t)} {name} = {z};"
        if self.target == "go":
            if isinstance(t, MapType):
                return f"{ind}{name} := {z}"
            return f"{ind}var {name} {self._render_type(t)}"
        if self.target == "rust":
            return f"{ind}let mut {name}: {self._render_type(t)} = {z};"
        if self.target == "kotlin":
            return f"{ind}var {name}: {self._render_type(t)} = {z}"
        if self.target == "php":
            return f"{ind}${name} = {z};"
        return f"{ind}{name} = {z}"

    def _render_stmt(self, stmt: Stmt) -> list[str]:
        ind = self._ind()

        if isinstance(stmt, ImportStmt):
            return self._render_import(stmt)

        if isinstance(stmt, DestructureObj):
            return self._render_destructure_obj(stmt)

        if isinstance(stmt, DestructureList):
            return self._render_destructure_list(stmt)

        if isinstance(stmt, VarDecl):
            return self._render_vardecl(stmt)

        if isinstance(stmt, Assign):
            return self._render_assign(stmt)

        if isinstance(stmt, AugAssign):
            return self._render_aug_assign(stmt)

        if isinstance(stmt, Print):
            return [f"{ind}{self._render_print(stmt)}"]

        if isinstance(stmt, ReadInput):
            return self._render_read_input(stmt)

        if isinstance(stmt, Return):
            if stmt.value is None:
                semi = "" if self.target in ("python", "go", "kotlin") else ";"
                return [f"{ind}return{semi}"]
            val = self._render_expr(stmt.value)
            if (
                self.target == "rust"
                and (self._current_return_type == STRING_TYPE or self._expr_type(stmt.value) == STRING_TYPE)
                and isinstance(stmt.value, Literal)
                and isinstance(stmt.value.value, str)
            ):
                val = f"({val}).to_string()"
            semi = "" if self.target in ("python", "go", "kotlin") else ";"
            return [f"{ind}return {val}{semi}"]

        if isinstance(stmt, ExprStmt):
            rendered = self._render_expr(stmt.expr)
            semi = "" if self.target in ("python", "go", "kotlin") else ";"
            return [f"{ind}{rendered}{semi}"]

        if isinstance(stmt, If):
            return self._render_if(stmt)

        if isinstance(stmt, While):
            return self._render_while(stmt)

        if isinstance(stmt, ForRange):
            return self._render_for_range(stmt)

        if isinstance(stmt, ForEach):
            return self._render_for_each(stmt)

        if isinstance(stmt, ForCStyle):
            return self._render_for_cstyle(stmt)

        if isinstance(stmt, Break):
            semi = "" if self.target in ("python", "go", "kotlin") else ";"
            return [f"{ind}break{semi}"]

        if isinstance(stmt, Continue):
            semi = "" if self.target in ("python", "go", "kotlin") else ";"
            return [f"{ind}continue{semi}"]

        if isinstance(stmt, Pass):
            return [f"{ind}pass"] if self.target == "python" else []

        if isinstance(stmt, TryCatch):
            return self._render_try_catch(stmt)

        if isinstance(stmt, Throw):
            return self._render_throw(stmt)

        if isinstance(stmt, DoWhile):
            return self._render_do_while(stmt)

        if isinstance(stmt, Switch):
            return self._render_switch(stmt)

        if isinstance(stmt, WithStmt):
            return self._render_with(stmt)

        if isinstance(stmt, AssertStmt):
            return self._render_assert(stmt)

        if isinstance(stmt, DeleteStmt):
            return self._render_delete(stmt)

        if isinstance(stmt, EnumDef):
            return [self._render_enum(stmt)]

        if isinstance(stmt, FuncDef):
            self._declare(stmt.name)
            return [self._render_function(stmt)]

        return []

    def _render_import(self, stmt: ImportStmt) -> list[str]:
        ind = self._ind()
        if self.target == "python":
            if stmt.names:
                items = ", ".join(f"{n} as {a}" if a else n for n, a in stmt.names)
                return [f"{ind}from {stmt.module} import {items}"]
            if stmt.alias and stmt.alias != stmt.module:
                return [f"{ind}import {stmt.module} as {stmt.alias}"]
            return [f"{ind}import {stmt.module}"]
        if self.target in ("js", "ts"):
            if stmt.names:
                items = ", ".join(f"{n}: {a}" if a else n for n, a in stmt.names)
                return [f'{ind}const {{ {items} }} = require("{stmt.module}");']
            alias = stmt.alias or stmt.module
            return [f'{ind}const {alias} = require("{stmt.module}");']
        if self.target == "php":
            return [f"{ind}// import {stmt.module}"]
        return [f"{ind}// import {stmt.module}"]

    def _render_destructure_obj(self, stmt: DestructureObj) -> list[str]:
        ind = self._ind()
        for _k, local_name, _d in stmt.bindings:
            self._declare(local_name)

        # Special clean handling for `const { X } = require('mod')` -> Python `from mod import X`
        if (
            self.target == "python"
            and isinstance(stmt.value, Call)
            and stmt.value.func == "require"
            and len(stmt.value.args) == 1
            and isinstance(stmt.value.args[0], Literal)
            and isinstance(stmt.value.args[0].value, str)
        ):
            mod = stmt.value.args[0].value
            items = ", ".join(
                f"{src} as {loc}" if src != loc else src for src, loc, _ in stmt.bindings
            )
            return [f"{ind}from {mod} import {items}"]

        val_str = self._render_expr(stmt.value)
        if self.target in ("js", "ts"):
            kw = "const" if stmt.is_const else "let"
            parts = []
            for src, loc, default in stmt.bindings:
                p = src if src == loc else f"{src}: {loc}"
                if default is not None:
                    p += f" = {self._render_expr(default)}"
                parts.append(p)
            return [f"{ind}{kw} {{ {', '.join(parts)} }} = {val_str};"]

        if self.target == "python":
            tmp = self._next_tmp("_obj")
            lines = [f"{ind}{tmp} = {val_str}"]
            for src, loc, default in stmt.bindings:
                d_str = self._render_expr(default) if default is not None else "None"
                lines.append(f'{ind}{loc} = {tmp}.get({json.dumps(src)}, {d_str})')
            return lines

        if self.target == "php":
            tmp = self._next_tmp("_obj")
            lines = [f"{ind}${tmp} = {val_str};"]
            for src, loc, default in stmt.bindings:
                d_str = self._render_expr(default) if default is not None else "null"
                lines.append(f"{ind}${loc} = ${tmp}['{src}'] ?? {d_str};")
            return lines

        # Generic extraction for other languages
        tmp = self._next_tmp("_obj")
        lines = [self._render_var_binding(tmp, val_str, UNKNOWN_TYPE, True)]
        for src, loc, default in stmt.bindings:
            access = f'{tmp}["{src}"]'
            if default is not None:
                access = f"({access} != null ? {access} : {self._render_expr(default)})"
            lines.append(self._render_var_binding(loc, access, UNKNOWN_TYPE, True))
        return lines

    def _render_destructure_list(self, stmt: DestructureList) -> list[str]:
        ind = self._ind()
        for n in stmt.names:
            self._declare(n)
        val_str = self._render_expr(stmt.value)
        if self.target == "python":
            return [f"{ind}{', '.join(stmt.names)} = {val_str}"]
        if self.target in ("js", "ts"):
            kw = "const" if stmt.is_const else "let"
            return [f"{ind}{kw} [{', '.join(stmt.names)}] = {val_str};"]
        tmp = self._next_tmp("_arr")
        lines = [self._render_var_binding(tmp, val_str, UNKNOWN_TYPE, True)]
        for i, n in enumerate(stmt.names):
            lines.append(self._render_var_binding(n, f"{tmp}[{i}]", UNKNOWN_TYPE, True))
        return lines

    def _render_vardecl(self, stmt: VarDecl) -> list[str]:
        ind = self._ind()
        t = self.analysis.stmt_var_types.get(id(stmt), stmt.type_hint or UNKNOWN_TYPE)
        is_new = not self._is_declared(stmt.name)
        self._declare(stmt.name)

        # Clean `const http = require('http')` -> Python `import http`
        if (
            self.target == "python"
            and isinstance(stmt.value, Call)
            and stmt.value.func == "require"
            and len(stmt.value.args) == 1
            and isinstance(stmt.value.args[0], Literal)
            and isinstance(stmt.value.args[0].value, str)
        ):
            mod = stmt.value.args[0].value
            if mod == stmt.name:
                return [f"{ind}import {mod}"]
            return [f"{ind}import {mod} as {stmt.name}"]

        if stmt.value is None:
            return [self._render_hoisted_decl(stmt.name, t)]

        val = self._render_expr(stmt.value, expected_type=t)
        return [self._render_var_binding(stmt.name, val, t, is_new)]

    def _render_assign(self, stmt: Assign) -> list[str]:
        ind = self._ind()
        if isinstance(stmt.target, Var):
            name = stmt.target.name
            is_new = not self._is_declared(name)
            self._declare(name)
            t = self.analysis.stmt_var_types.get(id(stmt), self._expr_type(stmt.value))
            val = self._render_expr(stmt.value, expected_type=t)
            return [self._render_var_binding(name, val, t, is_new)]

        # Java List/Map element assignment: `list.set(i, v)` / `map.put(k, v)`
        if self.target == "java" and isinstance(stmt.target, Index):
            tt = self._expr_type(stmt.target.target)
            target_s = self._render_expr(stmt.target.target)
            idx_s = self._render_expr(stmt.target.index)
            val_s = self._render_expr(stmt.value)
            if isinstance(tt, MapType):
                return [f"{ind}{target_s}.put({idx_s}, {val_s});"]
            return [f"{ind}{target_s}.set({idx_s}, {val_s});"]

        # Rust Map insert: `map.insert(k, v);`
        if self.target == "rust" and isinstance(stmt.target, Index):
            tt = self._expr_type(stmt.target.target)
            target_s = self._render_expr(stmt.target.target)
            idx_s = self._render_expr(stmt.target.index)
            val_s = self._render_expr(stmt.value)
            if isinstance(tt, MapType):
                if tt.key == STRING_TYPE and isinstance(stmt.target.index, Literal):
                    idx_s = f"({idx_s}).to_string()"
                if tt.value == STRING_TYPE and isinstance(stmt.value, Literal):
                    val_s = f"({val_s}).to_string()"
                return [f"{ind}{target_s}.insert({idx_s}, {val_s});"]
            return [f"{ind}{target_s}[({idx_s}) as usize] = {val_s};"]

        lhs = self._render_expr(stmt.target)
        rhs = self._render_expr(stmt.value)
        if self.target == "rust" and self._expr_type(stmt.value) == STRING_TYPE and isinstance(stmt.value, Literal):
            rhs = f"({rhs}).to_string()"
        semi = "" if self.target in ("python", "go", "kotlin") else ";"
        return [f"{ind}{lhs} = {rhs}{semi}"]

    def _render_var_binding(self, name: str, val: str, t: IRType, is_new: bool) -> str:
        ind = self._ind()
        if self.target == "python":
            return f"{ind}{name} = {val}"
        if self.target == "js":
            decl = "let " if is_new else ""
            return f"{ind}{decl}{name} = {val};"
        if self.target == "ts":
            if is_new:
                if isinstance(t, MapType) and t.key != UNKNOWN_TYPE and t.value != UNKNOWN_TYPE:
                    return f"{ind}let {name}: {self._render_type(t)} = {val};"
                return f"{ind}let {name} = {val};"
            return f"{ind}{name} = {val};"
        if self.target == "php":
            return f"{ind}${name} = {val};"
        if self.target in ("java", "csharp"):
            if is_new:
                if t != UNKNOWN_TYPE and (isinstance(t, (ListType, MapType)) or val == "null"):
                    return f"{ind}{self._render_type(t)} {name} = {val};"
                return f"{ind}var {name} = {val};"
            return f"{ind}{name} = {val};"
        if self.target == "go":
            return f"{ind}{name} := {val}" if is_new else f"{ind}{name} = {val}"
        if self.target == "cpp":
            if is_new:
                if isinstance(t, (ListType, MapType)):
                    return f"{ind}{self._render_type(t)} {name} = {val};"
                return f"{ind}auto {name} = {val};"
            return f"{ind}{name} = {val};"
        if self.target == "rust":
            already_string = (
                val.endswith(".to_string()")
                or val.endswith(".to_uppercase()")
                or val.endswith(".to_lowercase()")
                or val.startswith("format!")
                or val.startswith("String::")
            )
            if t == STRING_TYPE and not already_string:
                val = f"({val}).to_string()"
            return f"{ind}let mut {name} = {val};" if is_new else f"{ind}{name} = {val};"
        if self.target == "kotlin":
            return f"{ind}var {name} = {val}" if is_new else f"{ind}{name} = {val}"
        return f"{ind}{name} = {val}"

    def _render_aug_assign(self, stmt: AugAssign) -> list[str]:
        ind = self._ind()
        lhs = self._render_expr(stmt.target)
        rhs = self._render_expr(stmt.value)
        if stmt.op == "+" and self._expr_type(stmt.target) == STRING_TYPE and self.target == "php":
            return [f"{ind}{lhs} .= {rhs};"]
        if stmt.op == "+" and self._expr_type(stmt.target) == STRING_TYPE and self.target == "rust":
            return [f"{ind}{lhs}.push_str(&({rhs}));"]
        if stmt.op == "//":
            if self.target == "python":
                return [f"{ind}{lhs} //= {rhs}"]
            if self.target in ("java", "csharp", "cpp", "rust"):
                return [f"{ind}{lhs} /= {rhs};"]
            if self.target in ("go", "kotlin"):
                return [f"{ind}{lhs} /= {rhs}"]
            return self._render_assign(
                Assign(stmt.target, BinOp(stmt.target, "//", stmt.value, lineno=stmt.lineno), lineno=stmt.lineno)
            )
        semi = "" if self.target in ("python", "go", "kotlin") else ";"
        return [f"{ind}{lhs} {stmt.op}= {rhs}{semi}"]

    def _render_print(self, stmt: Print) -> str:
        rendered = [self._render_expr(a) for a in stmt.args]
        if self.target == "python":
            return f"print({', '.join(rendered)})"
        if self.target in ("js", "ts"):
            return f"console.log({', '.join(rendered)});"
        if self.target == "java":
            if not rendered:
                return "System.out.println();"
            if len(rendered) == 1:
                return f"System.out.println({rendered[0]});"
            return f'System.out.println({" + \" \" + ".join(rendered)});'
        if self.target == "csharp":
            if not rendered:
                return "Console.WriteLine();"
            if len(rendered) == 1:
                return f"Console.WriteLine({rendered[0]});"
            return f'Console.WriteLine({" + \" \" + ".join(rendered)});'
        if self.target == "go":
            return f"fmt.Println({', '.join(rendered)})"
        if self.target == "cpp":
            if not rendered:
                return "std::cout << std::endl;"
            return "std::cout << " + ' << " " << '.join(rendered) + " << std::endl;"
        if self.target == "rust":
            if not rendered:
                return 'println!();'
            fmt = " ".join(["{}"] * len(rendered))
            return f'println!("{fmt}", {", ".join(rendered)});'
        if self.target == "php":
            if not rendered:
                return 'echo "";'
            if len(rendered) == 1:
                return f"echo {rendered[0]};"
            return f'echo {" . \' \' . ".join(rendered)};'
        if self.target == "kotlin":
            if not rendered:
                return "println()"
            if len(rendered) == 1:
                return f"println({rendered[0]})"
            joined = " ".join(f"${{{r}}}" for r in rendered)
            return f'println("{joined}")'
        return ""

    def _render_read_input(self, stmt: ReadInput) -> list[str]:
        ind = self._ind()
        if not stmt.targets:
            return []
        if self.target == "cpp":
            chain = " >> ".join(self._render_expr(t) for t in stmt.targets)
            return [f"{ind}std::cin >> {chain};"]
        if self.target == "go":
            args = ", ".join(f"&{self._render_expr(t)}" for t in stmt.targets)
            return [f"{ind}fmt.Scan({args})"]

        lines: list[str] = []
        for t in stmt.targets:
            t_s = self._render_expr(t)
            tt = self._expr_type(t)
            if self.target == "python":
                if tt == INT_TYPE:
                    lines.append(f"{ind}{t_s} = int(input())")
                elif tt == FLOAT_TYPE:
                    lines.append(f"{ind}{t_s} = float(input())")
                else:
                    lines.append(f"{ind}{t_s} = input()")
            elif self.target in ("js", "ts"):
                if tt in (INT_TYPE, FLOAT_TYPE):
                    lines.append(f"{ind}{t_s} = Number(prompt());")
                else:
                    lines.append(f"{ind}{t_s} = prompt();")
            elif self.target == "java":
                if tt == INT_TYPE:
                    lines.append(f"{ind}{t_s} = _sc.nextInt();")
                elif tt == FLOAT_TYPE:
                    lines.append(f"{ind}{t_s} = _sc.nextDouble();")
                else:
                    lines.append(f"{ind}{t_s} = _sc.next();")
            elif self.target == "csharp":
                if tt == INT_TYPE:
                    lines.append(f"{ind}{t_s} = int.Parse(Console.ReadLine());")
                elif tt == FLOAT_TYPE:
                    lines.append(f"{ind}{t_s} = double.Parse(Console.ReadLine());")
                else:
                    lines.append(f"{ind}{t_s} = Console.ReadLine();")
            elif self.target == "rust":
                tmp = self._next_tmp("_in")
                lines.append(f"{ind}let mut {tmp} = String::new();")
                lines.append(f"{ind}std::io::stdin().read_line(&mut {tmp}).unwrap();")
                if tt == INT_TYPE:
                    lines.append(f"{ind}{t_s} = {tmp}.trim().parse::<i64>().unwrap();")
                elif tt == FLOAT_TYPE:
                    lines.append(f"{ind}{t_s} = {tmp}.trim().parse::<f64>().unwrap();")
                else:
                    lines.append(f"{ind}{t_s} = {tmp}.trim().to_string();")
            elif self.target == "php":
                if tt == INT_TYPE:
                    lines.append(f"{ind}{t_s} = intval(trim(fgets(STDIN)));")
                elif tt == FLOAT_TYPE:
                    lines.append(f"{ind}{t_s} = floatval(trim(fgets(STDIN)));")
                else:
                    lines.append(f"{ind}{t_s} = trim(fgets(STDIN));")
            elif self.target == "kotlin":
                if tt == INT_TYPE:
                    lines.append(f"{ind}{t_s} = readLine()!!.trim().toInt()")
                elif tt == FLOAT_TYPE:
                    lines.append(f"{ind}{t_s} = readLine()!!.trim().toDouble()")
                else:
                    lines.append(f"{ind}{t_s} = readLine()!!")
        return lines

    def _render_if(self, stmt: If) -> list[str]:
        ind = self._ind()
        if self.target == "python":
            lines = [f"{ind}if {self._render_expr(stmt.test)}:"]
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.body) or [f"{self._ind()}pass"])
            self.scopes.pop()
            self.indent -= 1
            for cond, body in stmt.elifs:
                lines.append(f"{ind}elif {self._render_expr(cond)}:")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(body) or [f"{self._ind()}pass"])
                self.scopes.pop()
                self.indent -= 1
            if stmt.orelse:
                lines.append(f"{ind}else:")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(stmt.orelse) or [f"{self._ind()}pass"])
                self.scopes.pop()
                self.indent -= 1
            return lines

        no_parens = self.target in ("go", "rust")
        cond_s = self._render_expr(stmt.test)
        lines = [f"{ind}if {cond_s} {{" if no_parens else f"{ind}if ({cond_s}) {{"]
        self.indent += 1
        self.scopes.append(set())
        lines.extend(self._render_stmts(stmt.body))
        self.scopes.pop()
        self.indent -= 1
        for cond, body in stmt.elifs:
            c_s = self._render_expr(cond)
            lines.append(f"{ind}}} else if {c_s} {{" if no_parens else f"{ind}}} else if ({c_s}) {{")
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(body))
            self.scopes.pop()
            self.indent -= 1
        if stmt.orelse:
            lines.append(f"{ind}}} else {{")
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.orelse))
            self.scopes.pop()
            self.indent -= 1
        lines.append(f"{ind}}}")
        return lines

    def _render_while(self, stmt: While) -> list[str]:
        ind = self._ind()
        cond = self._render_expr(stmt.test)
        if self.target == "python":
            lines = [f"{ind}while {cond}:"]
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.body) or [f"{self._ind()}pass"])
            self.scopes.pop()
            self.indent -= 1
            return lines
        if self.target == "go":
            header = f"{ind}for {{" if cond == "true" else f"{ind}for {cond} {{"
        elif self.target == "rust":
            header = f"{ind}loop {{" if cond == "true" else f"{ind}while {cond} {{"
        else:
            header = f"{ind}while ({cond}) {{"
        lines = [header]
        self.indent += 1
        self.scopes.append(set())
        lines.extend(self._render_stmts(stmt.body))
        self.scopes.pop()
        self.indent -= 1
        lines.append(f"{ind}}}")
        return lines

    def _render_for_range(self, stmt: ForRange) -> list[str]:
        ind = self._ind()
        var = stmt.var
        start = self._render_expr(stmt.start)
        stop = self._render_expr(stmt.stop)
        step_num = self._const_int(stmt.step)
        negative = step_num is not None and step_num < 0
        step_str = self._render_expr(stmt.step) if stmt.step is not None else "1"

        if self.target == "python":
            py_stop = (
                f"({stop} - 1)" if (stmt.inclusive and negative)
                else (f"({stop} + 1)" if stmt.inclusive else stop)
            )
            if stmt.step is not None:
                rng = f"range({start}, {py_stop}, {step_str})"
            elif start == "0":
                rng = f"range({py_stop})"
            else:
                rng = f"range({start}, {py_stop})"
            lines = [f"{ind}for {var} in {rng}:"]
            self.indent += 1
            self.scopes.append({var})
            lines.extend(self._render_stmts(stmt.body) or [f"{self._ind()}pass"])
            self.scopes.pop()
            self.indent -= 1
            return lines

        if self.target == "rust" and stmt.step is None:
            op = "..=" if stmt.inclusive else ".."
            header = f"{ind}for {var} in ({start}){op}({stop}) {{"
        elif self.target == "kotlin":
            if negative:
                abs_step = str(abs(step_num)) if step_num is not None else f"-({step_str})"
                k_stop = stop if stmt.inclusive else f"({stop} + 1)"
                step_part = f" step {abs_step}" if abs_step != "1" else ""
                header = f"{ind}for ({var} in ({start}) downTo ({k_stop}){step_part}) {{"
            else:
                op = ".." if stmt.inclusive else "until"
                step_part = f" step {step_str}" if stmt.step is not None else ""
                header = f"{ind}for ({var} in ({start}) {op} ({stop}){step_part}) {{"
        elif self.target == "rust":
            # Rust with custom step -> while loop
            cmp_op = (">=" if stmt.inclusive else ">") if negative else ("<=" if stmt.inclusive else "<")
            lines = [
                f"{ind}let mut {var} = {start};",
                f"{ind}while {var} {cmp_op} {stop} {{",
            ]
            self.indent += 1
            self.scopes.append({var})
            lines.extend(self._render_stmts(stmt.body))
            lines.append(f"{self._ind()}{var} += {step_str};")
            self.scopes.pop()
            self.indent -= 1
            lines.append(f"{ind}}}")
            return lines
        else:
            cmp_op = (">=" if stmt.inclusive else ">") if negative else ("<=" if stmt.inclusive else "<")
            if self.target == "php":
                v = f"${var}"
                upd = f"{v}++" if step_str == "1" else f"{v} += {step_str}"
                header = f"{ind}for ({v} = {start}; {v} {cmp_op} {stop}; {upd}) {{"
            elif self.target == "go":
                upd = f"{var}++" if step_str == "1" else f"{var} += {step_str}"
                header = f"{ind}for {var} := {start}; {var} {cmp_op} {stop}; {upd} {{"
            elif self.target in ("js", "ts"):
                upd = f"{var}++" if step_str == "1" else f"{var} += {step_str}"
                header = f"{ind}for (let {var} = {start}; {var} {cmp_op} {stop}; {upd}) {{"
            else:
                # Java, C#, C++
                upd = f"{var}++" if step_str == "1" else f"{var} += {step_str}"
                header = f"{ind}for (int {var} = {start}; {var} {cmp_op} {stop}; {upd}) {{"

        lines = [header]
        self.indent += 1
        self.scopes.append({var})
        lines.extend(self._render_stmts(stmt.body))
        self.scopes.pop()
        self.indent -= 1
        lines.append(f"{ind}}}")
        return lines

    def _render_for_each(self, stmt: ForEach) -> list[str]:
        ind = self._ind()
        var = stmt.var
        it = self._render_expr(stmt.iterable)
        if self.target == "python":
            lines = [f"{ind}for {var} in {it}:"]
            self.indent += 1
            self.scopes.append({var})
            lines.extend(self._render_stmts(stmt.body) or [f"{self._ind()}pass"])
            self.scopes.pop()
            self.indent -= 1
            return lines
        if self.target in ("js", "ts"):
            kw = "in" if stmt.is_keys else "of"
            header = f"{ind}for (const {var} {kw} {it}) {{"
        elif self.target == "java":
            iter_s = f"{it}.keySet()" if stmt.is_keys else it
            header = f"{ind}for (var {var} : {iter_s}) {{"
        elif self.target == "csharp":
            iter_s = f"{it}.Keys" if stmt.is_keys else it
            header = f"{ind}foreach (var {var} in {iter_s}) {{"
        elif self.target == "go":
            header = f"{ind}for {var} := range {it} {{" if stmt.is_keys else f"{ind}for _, {var} := range {it} {{"
        elif self.target == "cpp":
            header = f"{ind}for (const auto& {var} : {it}) {{"
        elif self.target == "rust":
            iter_s = f"{it}.keys().cloned()" if stmt.is_keys else f"{it}.iter().cloned()"
            header = f"{ind}for {var} in {iter_s} {{"
        elif self.target == "php":
            header = f"{ind}foreach ({it} as ${var} => $_val) {{" if stmt.is_keys else f"{ind}foreach ({it} as ${var}) {{"
        elif self.target == "kotlin":
            iter_s = f"{it}.keys" if stmt.is_keys else it
            header = f"{ind}for ({var} in {iter_s}) {{"
        else:
            header = f"{ind}for ({var} in {it}) {{"

        lines = [header]
        self.indent += 1
        self.scopes.append({var})
        lines.extend(self._render_stmts(stmt.body))
        self.scopes.pop()
        self.indent -= 1
        lines.append(f"{ind}}}")
        return lines

    def _render_for_cstyle(self, stmt: ForCStyle) -> list[str]:
        ind = self._ind()
        # Python, Rust, Kotlin -> desugar to init + while(cond) { body; update }
        if self.target in ("python", "rust", "kotlin"):
            lines: list[str] = []
            if stmt.init is not None:
                lines.extend(self._render_stmt(stmt.init))
            cond = stmt.cond if stmt.cond is not None else Literal(True)
            body = list(stmt.body)
            if stmt.update is not None:
                body.append(stmt.update)
            lines.extend(self._render_while(While(test=cond, body=body, lineno=stmt.lineno)))
            return lines

        self.scopes.append(set())
        init_s = self._render_stmt(stmt.init)[0].strip().rstrip(";") if stmt.init else ""
        cond_s = self._render_expr(stmt.cond) if stmt.cond else ""
        upd_s = self._render_stmt(stmt.update)[0].strip().rstrip(";") if stmt.update else ""
        header = (
            f"{ind}for {init_s}; {cond_s}; {upd_s} {{"
            if self.target == "go"
            else f"{ind}for ({init_s}; {cond_s}; {upd_s}) {{"
        )
        lines = [header]
        self.indent += 1
        lines.extend(self._render_stmts(stmt.body))
        self.indent -= 1
        self.scopes.pop()
        lines.append(f"{ind}}}")
        return lines

    def _render_try_catch(self, stmt: TryCatch) -> list[str]:
        ind = self._ind()
        err = stmt.err_var or "err"
        if self.target == "python":
            lines = [f"{ind}try:"]
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.try_body) or [f"{self._ind()}pass"])
            self.scopes.pop()
            self.indent -= 1
            if stmt.catch_body:
                ex_hdr = f"{ind}except Exception as {stmt.err_var}:" if stmt.err_var else f"{ind}except Exception:"
                lines.append(ex_hdr)
                self.indent += 1
                self.scopes.append({err})
                lines.extend(self._render_stmts(stmt.catch_body) or [f"{self._ind()}pass"])
                self.scopes.pop()
                self.indent -= 1
            if stmt.finally_body:
                lines.append(f"{ind}finally:")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(stmt.finally_body) or [f"{self._ind()}pass"])
                self.scopes.pop()
                self.indent -= 1
            return lines

        if self.target in ("go", "rust"):
            # Structured fallback for languages without try/catch exceptions
            lines = [f"{ind}// try"]
            lines.extend(self._render_stmts(stmt.try_body))
            if stmt.finally_body:
                lines.append(f"{ind}// finally")
                lines.extend(self._render_stmts(stmt.finally_body))
            return lines

        lines = [f"{ind}try {{"]
        self.indent += 1
        self.scopes.append(set())
        lines.extend(self._render_stmts(stmt.try_body))
        self.scopes.pop()
        self.indent -= 1
        if stmt.catch_body:
            if self.target in ("js", "ts"):
                c_hdr = f"{ind}}} catch ({err}) {{"
            elif self.target == "java":
                c_hdr = f"{ind}}} catch (Exception {err}) {{"
            elif self.target == "csharp":
                c_hdr = f"{ind}}} catch (Exception {err}) {{"
            elif self.target == "cpp":
                c_hdr = f"{ind}}} catch (const std::exception& {err}) {{"
            elif self.target == "php":
                c_hdr = f"{ind}}} catch (Exception ${err}) {{"
            elif self.target == "kotlin":
                c_hdr = f"{ind}}} catch ({err}: Exception) {{"
            else:
                c_hdr = f"{ind}}} catch ({err}) {{"
            lines.append(c_hdr)
            self.indent += 1
            self.scopes.append({err})
            lines.extend(self._render_stmts(stmt.catch_body))
            self.scopes.pop()
            self.indent -= 1
        if stmt.finally_body:
            lines.append(f"{ind}}} finally {{")
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.finally_body))
            self.scopes.pop()
            self.indent -= 1
        lines.append(f"{ind}}}")
        return lines

    def _render_throw(self, stmt: Throw) -> list[str]:
        ind = self._ind()
        msg = self._render_expr(stmt.message)
        if self.target == "python":
            return [f"{ind}raise Exception({msg})"]
        if self.target in ("js", "ts"):
            return [f"{ind}throw new Error({msg});"]
        if self.target == "java":
            return [f"{ind}throw new RuntimeException({msg});"]
        if self.target == "csharp":
            return [f"{ind}throw new Exception({msg});"]
        if self.target == "go":
            return [f"{ind}panic({msg})"]
        if self.target == "cpp":
            return [f"{ind}throw std::runtime_error({msg});"]
        if self.target == "rust":
            return [f'{ind}panic!("{{}}", {msg});']
        if self.target == "php":
            return [f"{ind}throw new Exception({msg});"]
        if self.target == "kotlin":
            return [f"{ind}throw RuntimeException({msg})"]
        return []

    def _render_do_while(self, stmt: DoWhile) -> list[str]:
        ind = self._ind()
        cond = self._render_expr(stmt.test)
        if self.target == "python":
            lines = [f"{ind}while True:"]
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.body))
            lines.append(f"{self._ind()}if not ({cond}):")
            lines.append(f"{self._ind(1)}break")
            self.scopes.pop()
            self.indent -= 1
            return lines
        if self.target == "go":
            lines = [f"{ind}for {{"]
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.body))
            lines.append(f"{self._ind()}if !({cond}) {{ break }}")
            self.scopes.pop()
            self.indent -= 1
            lines.append(f"{ind}}}")
            return lines
        if self.target == "rust":
            lines = [f"{ind}loop {{"]
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.body))
            lines.append(f"{self._ind()}if !({cond}) {{ break; }}")
            self.scopes.pop()
            self.indent -= 1
            lines.append(f"{ind}}}")
            return lines
        lines = [f"{ind}do {{"]
        self.indent += 1
        self.scopes.append(set())
        lines.extend(self._render_stmts(stmt.body))
        self.scopes.pop()
        self.indent -= 1
        semi = "" if self.target == "kotlin" else ";"
        lines.append(f"{ind}}} while ({cond}){semi}")
        return lines

    def _render_switch(self, stmt: Switch) -> list[str]:
        ind = self._ind()
        subj = self._render_expr(stmt.subject)
        if self.target == "python":
            lines = [f"{ind}match {subj}:"]
            self.indent += 1
            for vals, body in stmt.cases:
                pat = " | ".join(self._render_expr(v) for v in vals)
                lines.append(f"{self._ind()}case {pat}:")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(body) or [f"{self._ind()}pass"])
                self.scopes.pop()
                self.indent -= 1
            if stmt.default:
                lines.append(f"{self._ind()}case _:")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(stmt.default) or [f"{self._ind()}pass"])
                self.scopes.pop()
                self.indent -= 1
            self.indent -= 1
            return lines
        if self.target == "go":
            lines = [f"{ind}switch {subj} {{"]
            for vals, body in stmt.cases:
                pat = ", ".join(self._render_expr(v) for v in vals)
                lines.append(f"{ind}case {pat}:")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(body))
                self.scopes.pop()
                self.indent -= 1
            if stmt.default:
                lines.append(f"{ind}default:")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(stmt.default))
                self.scopes.pop()
                self.indent -= 1
            lines.append(f"{ind}}}")
            return lines
        if self.target == "rust":
            lines = [f"{ind}match {subj} {{"]
            self.indent += 1
            for vals, body in stmt.cases:
                pat = " | ".join(self._render_expr(v) for v in vals)
                lines.append(f"{self._ind()}{pat} => {{")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(body))
                self.scopes.pop()
                self.indent -= 1
                lines.append(f"{self._ind()}}}")
            lines.append(f"{self._ind()}_ => {{")
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.default))
            self.scopes.pop()
            self.indent -= 1
            lines.append(f"{self._ind()}}}")
            self.indent -= 1
            lines.append(f"{ind}}}")
            return lines
        if self.target == "kotlin":
            lines = [f"{ind}when ({subj}) {{"]
            self.indent += 1
            for vals, body in stmt.cases:
                pat = ", ".join(self._render_expr(v) for v in vals)
                lines.append(f"{self._ind()}{pat} -> {{")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(body))
                self.scopes.pop()
                self.indent -= 1
                lines.append(f"{self._ind()}}}")
            if stmt.default:
                lines.append(f"{self._ind()}else -> {{")
                self.indent += 1
                self.scopes.append(set())
                lines.extend(self._render_stmts(stmt.default))
                self.scopes.pop()
                self.indent -= 1
                lines.append(f"{self._ind()}}}")
            self.indent -= 1
            lines.append(f"{ind}}}")
            return lines
        # C++ switch only supports integral types; use if/else if for float/string/unknown
        if self.target == "cpp" and self._expr_type(stmt.subject) != INT_TYPE:
            elifs: list[tuple[Expr, list[Stmt]]] = []
            first_cond: Expr | None = None
            first_body: list[Stmt] = []
            for vals, body in stmt.cases:
                cmps = [Compare(stmt.subject, "==", v, lineno=stmt.lineno) for v in vals]
                cond = cmps[0] if len(cmps) == 1 else BoolOp("or", cmps, lineno=stmt.lineno)
                if first_cond is None:
                    first_cond = cond
                    first_body = body
                else:
                    elifs.append((cond, body))
            if first_cond is not None:
                return self._render_if(
                    If(test=first_cond, body=first_body, elifs=elifs, orelse=stmt.default, lineno=stmt.lineno)
                )
            return self._render_stmts(stmt.default)

        # JS / TS / Java / C# / C++ / PHP
        lines = [f"{ind}switch ({subj}) {{"]
        self.indent += 1
        for vals, body in stmt.cases:
            for v in vals:
                lines.append(f"{self._ind()}case {self._render_expr(v)}:")
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(body))
            if not (body and isinstance(body[-1], Return)):
                lines.append(f"{self._ind()}break;")
            self.scopes.pop()
            self.indent -= 1
        if stmt.default:
            lines.append(f"{self._ind()}default:")
            self.indent += 1
            self.scopes.append(set())
            lines.extend(self._render_stmts(stmt.default))
            self.scopes.pop()
            self.indent -= 1
        self.indent -= 1
        lines.append(f"{ind}}}")
        return lines

    def _render_with(self, stmt: WithStmt) -> list[str]:
        ind = self._ind()
        ctx = self._render_expr(stmt.context)
        if self.target == "python":
            hdr = f"{ind}with {ctx} as {stmt.var}:" if stmt.var else f"{ind}with {ctx}:"
            lines = [hdr]
            self.indent += 1
            self.scopes.append({stmt.var} if stmt.var else set())
            lines.extend(self._render_stmts(stmt.body) or [f"{self._ind()}pass"])
            self.scopes.pop()
            self.indent -= 1
            return lines
        var = stmt.var or self._next_tmp("_ctx")
        lines = [self._render_var_binding(var, ctx, UNKNOWN_TYPE, True)]
        if self.target == "go":
            lines.append(f"{ind}defer {var}.Close()")
            lines.extend(self._render_stmts(stmt.body))
            return lines
        close_call = ExprStmt(MethodCall(Var(var), "close", []))
        return lines + self._render_try_catch(
            TryCatch(try_body=stmt.body, finally_body=[close_call], lineno=stmt.lineno)
        )

    def _render_assert(self, stmt: AssertStmt) -> list[str]:
        ind = self._ind()
        test = self._render_expr(stmt.test)
        msg = self._render_expr(stmt.message) if stmt.message else self._render_literal(Literal("Assertion failed"))
        if self.target == "python":
            return [f"{ind}assert {test}, {msg}" if stmt.message else f"{ind}assert {test}"]
        return self._render_if(
            If(test=UnaryOp("not", stmt.test), body=[Throw(message=stmt.message or Literal("Assertion failed"))])
        )

    def _render_delete(self, stmt: DeleteStmt) -> list[str]:
        ind = self._ind()
        if self.target == "python":
            return [f"{ind}del {self._render_expr(stmt.target)}"]
        if self.target in ("js", "ts"):
            return [f"{ind}delete {self._render_expr(stmt.target)};"]
        if self.target == "php":
            return [f"{ind}unset({self._render_expr(stmt.target)});"]
        if isinstance(stmt.target, Index):
            t_s = self._render_expr(stmt.target.target)
            k_s = self._render_expr(stmt.target.index)
            if self.target == "go":
                return [f"{ind}delete({t_s}, {k_s})"]
            if self.target == "cpp":
                return [f"{ind}{t_s}.erase({k_s});"]
            if self.target in ("java", "kotlin", "rust"):
                semi = "" if self.target == "kotlin" else ";"
                return [f"{ind}{t_s}.remove({k_s}){semi}"]
            if self.target == "csharp":
                return [f"{ind}{t_s}.Remove({k_s});"]
        return []

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def _render_expr(self, expr: Expr, expected_type: IRType | None = None) -> str:
        if isinstance(expr, Literal):
            return self._render_literal(expr)

        if isinstance(expr, Var):
            if expr.name == "self":
                if self.target in ("python", "go", "rust"):
                    return "self"
                if self.target == "php":
                    return "$this"
                return "this"
            if self.target == "php":
                return f"${expr.name}"
            return expr.name

        if isinstance(expr, RegexLit):
            if self.target in ("js", "ts"):
                return f"/{expr.pattern}/{expr.flags}"
            if self.target == "python":
                self._py_extra_imports.add("import re")
                py_pat = expr.pattern.replace("\\/", "/").replace('"', '\\"')
                flags_map = {"i": "re.IGNORECASE", "m": "re.MULTILINE", "s": "re.DOTALL"}
                py_flags = " | ".join(flags_map[c] for c in expr.flags if c in flags_map)
                if py_flags:
                    return f're.compile(r"{py_pat}", {py_flags})'
                return f're.compile(r"{py_pat}")'
            return json.dumps(expr.pattern)

        if isinstance(expr, Await):
            inner = self._render_expr(expr.expr)
            if self.target in ("python", "js", "ts", "csharp"):
                return f"await {inner}"
            return inner

        if isinstance(expr, Spread):
            inner = self._render_expr(expr.expr)
            if self.target in ("js", "ts", "php"):
                return f"...{inner}"
            if self.target == "python":
                return f"*{inner}"
            return inner

        if isinstance(expr, SetLit):
            elts = ", ".join(self._render_expr(e) for e in expr.elements)
            if self.target == "python":
                return f"{{{elts}}}" if elts else "set()"
            if self.target in ("js", "ts"):
                return f"new Set([{elts}])"
            if self.target == "java":
                return f"new HashSet<>(Arrays.asList({elts}))"
            if self.target == "csharp":
                return f"new HashSet<object> {{ {elts} }}"
            if self.target == "kotlin":
                return f"mutableSetOf({elts})"
            return f"[{elts}]"

        if isinstance(expr, TypeOf):
            op = self._render_expr(expr.operand)
            if self.target == "python":
                return f"type({op}).__name__"
            if self.target in ("js", "ts"):
                return f"(typeof {op})"
            if self.target == "php":
                return f"gettype({op})"
            if self.target == "go":
                return f'fmt.Sprintf("%T", {op})'
            return f"typeof({op})"

        if isinstance(expr, InstanceOf):
            op = self._render_expr(expr.operand)
            if self.target == "python":
                return f"isinstance({op}, {expr.class_name})"
            if self.target in ("js", "ts", "java", "php"):
                return f"({op} instanceof {expr.class_name})"
            if self.target in ("csharp", "kotlin"):
                return f"({op} is {expr.class_name})"
            return f"({op} instanceof {expr.class_name})"

        if isinstance(expr, NullishCoalesce):
            l_s = self._render_expr(expr.left)
            r_s = self._render_expr(expr.right)
            if self.target == "python":
                return f"({l_s} if {l_s} is not None else {r_s})"
            if self.target in ("js", "ts", "csharp", "php"):
                return f"({l_s} ?? {r_s})"
            if self.target == "kotlin":
                return f"({l_s} ?: {r_s})"
            return f"({l_s} != null ? {l_s} : {r_s})"

        if isinstance(expr, SuperCall):
            args = ", ".join(self._render_expr(a) for a in expr.args)
            if expr.method is None:
                if self.target == "python":
                    return f"super().__init__({args})"
                if self.target in ("js", "ts", "java"):
                    return f"super({args})"
                if self.target == "php":
                    return f"parent::__construct({args})"
                return f"super({args})"
            if self.target == "python":
                return f"super().{expr.method}({args})"
            if self.target == "php":
                return f"parent::{expr.method}({args})"
            if self.target == "csharp":
                return f"base.{expr.method}({args})"
            return f"super.{expr.method}({args})"

        if isinstance(expr, Lambda):
            return self._render_lambda(expr)

        if isinstance(expr, InterpolatedString):
            return self._render_interpolated(expr)

        if isinstance(expr, ListLit):
            t = expected_type if isinstance(expected_type, ListType) else self._expr_type(expr)
            return self._render_list_literal(expr, t if isinstance(t, ListType) else ListType(UNKNOWN_TYPE))

        if isinstance(expr, MapLit):
            t = expected_type if isinstance(expected_type, MapType) else self._expr_type(expr)
            return self._render_map_literal(expr, t if isinstance(t, MapType) else MapType(STRING_TYPE, UNKNOWN_TYPE))

        if isinstance(expr, BinOp):
            return self._render_binop(expr)

        if isinstance(expr, UnaryOp):
            operand = self._render_expr(expr.operand)
            if expr.op == "not":
                op = "not " if self.target == "python" else "!"
                return f"({op}{operand})"
            return f"({expr.op}{operand})"

        if isinstance(expr, BoolOp):
            if self.target == "python":
                op = "and" if expr.op == "and" else "or"
            else:
                op = "&&" if expr.op == "and" else "||"
            return "(" + f" {op} ".join(self._render_expr(v) for v in expr.values) + ")"

        if isinstance(expr, Compare):
            return self._render_compare(expr)

        if isinstance(expr, Ternary):
            c = self._render_expr(expr.test)
            t_v = self._render_expr(expr.if_true)
            f_v = self._render_expr(expr.if_false)
            if self.target == "python":
                return f"({t_v} if {c} else {f_v})"
            if self.target in ("rust", "kotlin"):
                return f"(if {c} {{ {t_v} }} else {{ {f_v} }})" if self.target == "rust" else f"(if ({c}) {t_v} else {f_v})"
            if self.target == "go":
                # Go has no ternary; use immediately-invoked closure
                rt = self._render_type(self._expr_type(expr))
                return f"(func() {rt} {{ if {c} {{ return {t_v} }}; return {f_v} }}())"
            return f"({c} ? {t_v} : {f_v})"

        if isinstance(expr, Index):
            tt = self._expr_type(expr.target)
            target_s = self._render_expr(expr.target)
            idx_s = self._render_expr(expr.index)
            if self.target == "java":
                if tt == STRING_TYPE:
                    return f"String.valueOf({target_s}.charAt({idx_s}))"
                return f"{target_s}.get({idx_s})"
            if self.target == "rust":
                if isinstance(tt, MapType):
                    if isinstance(expr.index, Literal) and isinstance(expr.index.value, str):
                        return f"{target_s}[{idx_s}].clone()"
                    return f"{target_s}[&{idx_s}].clone()"
                return f"{target_s}[({idx_s}) as usize].clone()"
            return f"{target_s}[{idx_s}]"

        if isinstance(expr, Slice):
            target_s = self._render_expr(expr.target)
            s_s = self._render_expr(expr.start) if expr.start is not None else "0"
            e_s = self._render_expr(expr.stop) if expr.stop is not None else ""
            if self.target == "python":
                return f"{target_s}[{s_s if expr.start else ''}:{e_s}]"
            if self.target in ("js", "ts"):
                return f"{target_s}.slice({s_s}{', ' + e_s if e_s else ''})"
            if self.target == "go":
                return f"{target_s}[{s_s}:{e_s}]"
            if self.target == "kotlin":
                return f"{target_s}.subList({s_s}, {e_s or f'{target_s}.size'})"
            return f"{target_s}.slice({s_s}{', ' + e_s if e_s else ''})"

        if isinstance(expr, Attr):
            return self._render_attr(expr)

        if isinstance(expr, NewObj):
            return self._render_new_obj(expr)

        if isinstance(expr, Call):
            return self._render_call(expr)

        if isinstance(expr, MethodCall):
            return self._render_method_call(expr)

        raise ConversionError("Expression is outside the supported subset.")

    def _render_literal(self, expr: Literal) -> str:
        v = expr.value
        if v is None:
            if self.target in ("java", "csharp", "go", "rust"):
                return "nil" if self.target == "go" else ("None" if self.target == "rust" else "null")
            return {
                "python": "None",
                "js": "null",
                "ts": "null",
                "cpp": "nullptr",
                "php": "null",
                "kotlin": "null",
            }[self.target]
        if isinstance(v, bool):
            return ("True" if v else "False") if self.target == "python" else ("true" if v else "false")
        if isinstance(v, str):
            if self.target == "php":
                return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"
            lit = json.dumps(v, ensure_ascii=False)
            if self.target == "cpp":
                return f"std::string({lit})"
            return lit
        return repr(v)

    def _render_lambda(self, expr: Lambda) -> str:
        if self.target in ("js", "ts"):
            async_kw = "async " if expr.is_async else ""
            p_list = ", ".join(
                f"{p.name} = {self._render_expr(p.default)}" if p.default is not None else p.name
                for p in expr.params
            )
            if expr.expr_body is not None:
                return f"{async_kw}({p_list}) => {self._render_expr(expr.expr_body)}"
            self.indent += 1
            self.scopes.append({p.name for p in expr.params})
            body_lines = self._render_stmts(expr.body)
            self.scopes.pop()
            self.indent -= 1
            return (
                f"{async_kw}({p_list}) => {{\n"
                + "\n".join(body_lines)
                + f"\n{self._ind()}}}"
            )

        if self.target == "python":
            p_list = ", ".join(p.name for p in expr.params)
            if expr.expr_body is not None and not expr.is_async:
                return f"(lambda {p_list}: {self._render_expr(expr.expr_body)})"
            # Hoist multi-statement / async callback as a clean local `def _cb_N(...)`!
            cb_name = self._next_tmp("_cb")
            async_kw = "async " if expr.is_async else ""
            ind = self._ind()
            header = f"{ind}{async_kw}def {cb_name}({p_list}):"
            self.indent += 1
            self.scopes.append({p.name for p in expr.params})
            if expr.expr_body is not None:
                body_lines = [f"{self._ind()}return {self._render_expr(expr.expr_body)}"]
            else:
                body_lines = self._render_stmts(expr.body) or [f"{self._ind()}pass"]
            self.scopes.pop()
            self.indent -= 1
            self._py_hoisted_defs.append("\n".join([header, *body_lines]))
            return cb_name

        if self.target == "php":
            p_list = ", ".join(f"${p.name}" for p in expr.params)
            if expr.expr_body is not None:
                return f"fn({p_list}) => {self._render_expr(expr.expr_body)}"
            self.indent += 1
            self.scopes.append({p.name for p in expr.params})
            body_lines = self._render_stmts(expr.body)
            self.scopes.pop()
            self.indent -= 1
            return f"function ({p_list}) {{\n" + "\n".join(body_lines) + f"\n{self._ind()}}}"

        # Java / C# / Kotlin / Rust / Go / C++ lambda syntax
        p_list = ", ".join(p.name for p in expr.params)
        if self.target == "kotlin":
            body_s = self._render_expr(expr.expr_body) if expr.expr_body else "; ".join(l.strip() for l in self._render_stmts(expr.body))
            return f"{{ {p_list} -> {body_s} }}"
        if self.target == "rust":
            body_s = self._render_expr(expr.expr_body) if expr.expr_body else "; ".join(l.strip() for l in self._render_stmts(expr.body))
            return f"|{p_list}| {{ {body_s} }}"
        if self.target == "cpp":
            p_cpp = ", ".join(f"auto {p.name}" for p in expr.params)
            body_s = f"return {self._render_expr(expr.expr_body)};" if expr.expr_body else " ".join(l.strip() for l in self._render_stmts(expr.body))
            return f"[&]({p_cpp}) {{ {body_s} }}"
        arrow = "=>" if self.target == "csharp" else "->"
        body_s = self._render_expr(expr.expr_body) if expr.expr_body else "{ " + " ".join(l.strip() for l in self._render_stmts(expr.body)) + " }"
        return f"({p_list}) {arrow} {body_s}"

    def _render_interpolated(self, expr: InterpolatedString) -> str:
        if not expr.parts:
            return self._render_literal(Literal(""))
        if self.target == "python":
            chunks: list[str] = []
            for p in expr.parts:
                if isinstance(p, Literal) and isinstance(p.value, str):
                    escaped = p.value.replace("\\", "\\\\").replace('"', '\\"').replace("{", "{{").replace("}", "}}").replace("\n", "\\n")
                    chunks.append(escaped)
                else:
                    chunks.append("{" + self._render_expr(p) + "}")
            return 'f"' + "".join(chunks) + '"'
        if self.target in ("js", "ts"):
            chunks = []
            for p in expr.parts:
                if isinstance(p, Literal) and isinstance(p.value, str):
                    escaped = p.value.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")
                    chunks.append(escaped)
                else:
                    chunks.append("${" + self._render_expr(p) + "}")
            return "`" + "".join(chunks) + "`"
        if self.target == "rust":
            fmt_chunks: list[str] = []
            args: list[str] = []
            for p in expr.parts:
                if isinstance(p, Literal) and isinstance(p.value, str):
                    fmt_chunks.append(p.value.replace("{", "{{").replace("}", "}}").replace('"', '\\"').replace("\n", "\\n"))
                else:
                    fmt_chunks.append("{}")
                    args.append(self._render_expr(p))
            return f'format!("{"".join(fmt_chunks)}", {", ".join(args)})'
        if self.target == "kotlin":
            chunks = []
            for p in expr.parts:
                if isinstance(p, Literal) and isinstance(p.value, str):
                    chunks.append(p.value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("\n", "\\n"))
                else:
                    chunks.append("${" + self._render_expr(p) + "}")
            return '"' + "".join(chunks) + '"'
        if self.target == "go":
            fmt_chunks = []
            args = []
            for p in expr.parts:
                if isinstance(p, Literal) and isinstance(p.value, str):
                    fmt_chunks.append(p.value.replace("%", "%%").replace('"', '\\"').replace("\n", "\\n"))
                else:
                    fmt_chunks.append("%v")
                    args.append(self._render_expr(p))
            return f'fmt.Sprintf("{"".join(fmt_chunks)}", {", ".join(args)})'
        # Java / C# / C++ / PHP -> string concatenation
        rendered_parts = []
        for p in expr.parts:
            if isinstance(p, Literal) and isinstance(p.value, str):
                rendered_parts.append(self._render_literal(p))
            elif self.target == "cpp" and self._expr_type(p) != STRING_TYPE:
                rendered_parts.append(f"std::to_string({self._render_expr(p)})")
            else:
                rendered_parts.append(self._render_expr(p))
        sep = " . " if self.target == "php" else " + "
        return "(" + sep.join(rendered_parts) + ")"

    def _render_list_literal(self, expr: ListLit, t: ListType) -> str:
        elts = []
        for e in expr.elements:
            s = self._render_expr(e)
            if self.target == "rust" and t.element == STRING_TYPE and isinstance(e, Literal):
                s = f"({s}).to_string()"
            elts.append(s)
        inner = ", ".join(elts)
        if self.target in ("python", "js", "ts", "php"):
            return f"[{inner}]"
        if self.target == "java":
            elem_t = self._render_boxed_type(t.element)
            if not elts:
                return f"new ArrayList<{elem_t}>()"
            return f"new ArrayList<{elem_t}>(Arrays.asList({inner}))"
        if self.target == "csharp":
            elem_t = self._render_type(t.element)
            return f"new List<{elem_t}> {{ {inner} }}"
        if self.target == "go":
            elem_t = self._render_type(t.element)
            return f"[]{elem_t}{{{inner}}}"
        if self.target == "cpp":
            elem_t = self._render_type(t.element)
            return f"std::vector<{elem_t}>{{{inner}}}"
        if self.target == "rust":
            return f"vec![{inner}]"
        if self.target == "kotlin":
            if not elts and t.element != UNKNOWN_TYPE:
                return f"mutableListOf<{self._render_type(t.element)}>()"
            return f"mutableListOf({inner})"
        return f"[{inner}]"

    def _render_map_literal(self, expr: MapLit, t: MapType) -> str:
        if self.target == "python":
            pairs = []
            for k, v in expr.entries:
                if isinstance(v, Spread):
                    pairs.append(f"**{self._render_expr(v.expr)}")
                else:
                    pairs.append(f"{self._render_expr(k)}: {self._render_expr(v)}")
            return "{" + ", ".join(pairs) + "}"
        if self.target in ("js", "ts"):
            pairs = []
            for k, v in expr.entries:
                if isinstance(v, Spread):
                    pairs.append(f"...{self._render_expr(v.expr)}")
                else:
                    pairs.append(f"{self._render_expr(k)}: {self._render_expr(v)}")
            return "{" + ", ".join(pairs) + "}"
        if self.target == "php":
            pairs = []
            for k, v in expr.entries:
                if isinstance(v, Spread):
                    pairs.append(f"...{self._render_expr(v.expr)}")
                else:
                    pairs.append(f"{self._render_expr(k)} => {self._render_expr(v)}")
            return "[" + ", ".join(pairs) + "]"
        if self.target == "java":
            kt, vt = self._render_boxed_type(t.key), self._render_boxed_type(t.value)
            if not expr.entries:
                return f"new HashMap<{kt}, {vt}>()"
            flat = ", ".join(f"{self._render_expr(k)}, {self._render_expr(v)}" for k, v in expr.entries if not isinstance(v, Spread))
            return f"new HashMap<{kt}, {vt}>(Map.of({flat}))"
        if self.target == "csharp":
            kt, vt = self._render_type(t.key), self._render_type(t.value)
            pairs = ", ".join(f"{{ {self._render_expr(k)}, {self._render_expr(v)} }}" for k, v in expr.entries if not isinstance(v, Spread))
            return f"new Dictionary<{kt}, {vt}> {{ {pairs} }}"
        if self.target == "go":
            kt, vt = self._render_type(t.key), self._render_type(t.value)
            pairs = ", ".join(f"{self._render_expr(k)}: {self._render_expr(v)}" for k, v in expr.entries if not isinstance(v, Spread))
            return f"map[{kt}]{vt}{{{pairs}}}"
        if self.target == "cpp":
            kt, vt = self._render_type(t.key), self._render_type(t.value)
            pairs = ", ".join(f"{{{self._render_expr(k)}, {self._render_expr(v)}}}" for k, v in expr.entries if not isinstance(v, Spread))
            return f"std::unordered_map<{kt}, {vt}>{{{pairs}}}"
        if self.target == "rust":
            if not expr.entries:
                return "HashMap::new()"
            pairs = []
            for k, v in expr.entries:
                if isinstance(v, Spread):
                    continue
                ks = self._render_expr(k)
                vs = self._render_expr(v)
                if t.key == STRING_TYPE and isinstance(k, Literal):
                    ks = f"({ks}).to_string()"
                if t.value == STRING_TYPE and isinstance(v, Literal):
                    vs = f"({vs}).to_string()"
                pairs.append(f"({ks}, {vs})")
            return f"HashMap::from([{', '.join(pairs)}])"
        if self.target == "kotlin":
            if not expr.entries:
                return f"mutableMapOf<{self._render_type(t.key)}, {self._render_type(t.value)}>()"
            pairs = ", ".join(f"{self._render_expr(k)} to {self._render_expr(v)}" for k, v in expr.entries if not isinstance(v, Spread))
            return f"mutableMapOf({pairs})"
        return "{}"

    def _render_binop(self, expr: BinOp) -> str:
        l_str = self._render_expr(expr.left)
        r_str = self._render_expr(expr.right)
        lt = self._expr_type(expr.left)
        rt = self._expr_type(expr.right)
        op = expr.op

        # String concatenation
        if op == "+" and (lt == STRING_TYPE or rt == STRING_TYPE):
            if self.target == "php":
                return f"({l_str} . {r_str})"
            if self.target == "rust":
                return f'format!("{{}}{{}}", {l_str}, {r_str})'
            if self.target == "python":
                if lt != STRING_TYPE and lt != UNKNOWN_TYPE:
                    l_str = f"str({l_str})"
                if rt != STRING_TYPE and rt != UNKNOWN_TYPE:
                    r_str = f"str({r_str})"
            elif self.target == "cpp":
                if lt != STRING_TYPE and lt != UNKNOWN_TYPE:
                    l_str = f"std::to_string({l_str})"
                if rt != STRING_TYPE and rt != UNKNOWN_TYPE:
                    r_str = f"std::to_string({r_str})"
            return f"({l_str} + {r_str})"

        # Float division `/`
        if op == "/":
            if self.target in ("python", "js", "ts", "php"):
                return f"({l_str} / {r_str})"
            if self.target in ("java", "csharp"):
                return f"((double) {l_str} / {r_str})"
            if self.target == "cpp":
                return f"(static_cast<double>({l_str}) / ({r_str}))"
            if self.target == "go":
                return f"(float64({l_str}) / float64({r_str}))"
            if self.target == "rust":
                return f"(({l_str} as f64) / ({r_str} as f64))"
            if self.target == "kotlin":
                return f"({l_str}.toDouble() / {r_str}.toDouble())"

        # Integer / floor division `//`
        if op == "//":
            if self.target == "python":
                return f"({l_str} // {r_str})"
            if self.target in ("js", "ts"):
                return f"Math.floor({l_str} / {r_str})"
            if self.target == "php":
                return f"intdiv({l_str}, {r_str})"
            return f"({l_str} / {r_str})"

        # Exponentiation `**`
        if op == "**":
            if self.target in ("python", "js", "ts", "php"):
                return f"({l_str} ** {r_str})"
            if self.target == "java":
                return f"Math.pow({l_str}, {r_str})"
            if self.target == "csharp":
                return f"Math.Pow({l_str}, {r_str})"
            if self.target == "go":
                return f"math.Pow(float64({l_str}), float64({r_str}))"
            if self.target == "cpp":
                return f"std::pow({l_str}, {r_str})"
            if self.target == "rust":
                return f"({l_str} as f64).powf({r_str} as f64)"
            if self.target == "kotlin":
                return f"Math.pow({l_str}.toDouble(), {r_str}.toDouble())"

        return f"({l_str} {op} {r_str})"

    def _render_compare(self, expr: Compare) -> str:
        l_str = self._render_expr(expr.left)
        r_str = self._render_expr(expr.right)
        lt = self._expr_type(expr.left)
        rt = self._expr_type(expr.right)
        op = expr.op

        # Membership: `x in container` / `x not in container`
        if op in ("in", "not in"):
            neg = op == "not in"
            if self.target == "python":
                return f"({l_str} {op} {r_str})"
            if self.target in ("js", "ts"):
                if isinstance(rt, MapType):
                    base = f"({l_str} in {r_str})"
                else:
                    base = f"{r_str}.includes({l_str})"
            elif self.target == "java":
                base = f"{r_str}.containsKey({l_str})" if isinstance(rt, MapType) else f"{r_str}.contains({l_str})"
            elif self.target == "csharp":
                base = f"{r_str}.ContainsKey({l_str})" if isinstance(rt, MapType) else f"{r_str}.Contains({l_str})"
            elif self.target == "kotlin":
                base = f"({l_str} in {r_str})"
            elif self.target == "php":
                base = f"array_key_exists({l_str}, {r_str})" if isinstance(rt, MapType) else f"in_array({l_str}, {r_str}, true)"
            elif self.target == "rust":
                base = f"{r_str}.contains_key(&{l_str})" if isinstance(rt, MapType) else f"{r_str}.contains(&{l_str})"
            elif self.target == "cpp":
                if isinstance(rt, MapType):
                    base = f"({r_str}.count({l_str}) > 0)"
                elif rt == STRING_TYPE:
                    base = f"({r_str}.find({l_str}) != std::string::npos)"
                else:
                    base = f"(std::find({r_str}.begin(), {r_str}.end(), {l_str}) != {r_str}.end())"
            elif self.target == "go":
                base = f"strings.Contains({r_str}, {l_str})" if rt == STRING_TYPE else f"func() bool {{ for _, _v := range {r_str} {{ if _v == {l_str} {{ return true }} }}; return false }}()"
            else:
                base = f"{r_str}.contains({l_str})"
            return f"(!{base})" if neg else base

        if self.target == "java" and lt == STRING_TYPE and rt == STRING_TYPE and op in ("==", "!="):
            eq = f"{l_str}.equals({r_str})"
            return f"(!{eq})" if op == "!=" else eq

        if self.target in ("js", "ts", "php") and op in ("==", "!="):
            strict_op = "===" if op == "==" else "!=="
            return f"({l_str} {strict_op} {r_str})"

        return f"({l_str} {op} {r_str})"

    def _render_attr(self, expr: Attr) -> str:
        # JS `process.env.FOO` -> Python `os.environ.get("FOO")`
        if (
            self.target == "python"
            and isinstance(expr.target, Attr)
            and isinstance(expr.target.target, Var)
            and expr.target.target.name == "process"
            and expr.target.name == "env"
        ):
            self._py_extra_imports.add("import os")
            return f'os.environ.get("{expr.name}")'

        t_str = self._render_expr(expr.target)
        if self.target == "python" and keyword.iskeyword(expr.name):
            return f'getattr({t_str}, "{expr.name}")'
        if self.target == "php":
            return f"{t_str}->{expr.name}"
        if self.target == "cpp" and isinstance(expr.target, Var) and expr.target.name == "self":
            return f"this->{expr.name}"
        return f"{t_str}.{expr.name}"

    def _render_new_obj(self, expr: NewObj) -> str:
        args = ", ".join(self._render_expr(a) for a in expr.args)
        # JS `new URL(u)` -> Python `urllib.parse.urlparse(u)`
        if self.target == "python" and expr.class_name == "URL":
            self._py_extra_imports.add("import urllib.parse")
            return f"urllib.parse.urlparse({args})"
        if self.target == "python" and expr.class_name == "Date":
            self._py_extra_imports.add("from datetime import datetime, timezone")
            return f"datetime.now(timezone.utc)"
        if self.target == "python":
            return f"{expr.class_name}({args})"
        if self.target in ("js", "ts", "java", "csharp", "php"):
            return f"new {expr.class_name}({args})"
        if self.target == "go":
            return f"New{expr.class_name}({args})"
        if self.target == "cpp":
            return f"{expr.class_name}({args})"
        if self.target == "rust":
            return f"{expr.class_name}::new({args})"
        if self.target == "kotlin":
            return f"{expr.class_name}({args})"
        return f"{expr.class_name}({args})"

    def _render_call(self, expr: Call) -> str:
        fn = expr.func
        args = [self._render_expr(a) for a in expr.args]
        arg_types = [self._expr_type(a) for a in expr.args]
        joined = ", ".join(args)

        # JS -> Python runtime helpers
        if self.target == "python":
            if fn == "decodeURIComponent":
                self._py_extra_imports.add("import urllib.parse")
                return f"urllib.parse.unquote({joined})"
            if fn == "encodeURIComponent":
                self._py_extra_imports.add("import urllib.parse")
                return f"urllib.parse.quote({joined})"

        # Normalized builtins
        if fn == "len" and len(args) == 1:
            a, at = args[0], arg_types[0]
            if self.target in ("python", "go"):
                return f"len({a})"
            if self.target in ("js", "ts"):
                return f"{a}.length"
            if self.target == "java":
                return f"{a}.length()" if at == STRING_TYPE else f"{a}.size()"
            if self.target == "csharp":
                return f"{a}.Length" if at == STRING_TYPE else f"{a}.Count"
            if self.target == "cpp":
                return f"static_cast<int>({a}.size())"
            if self.target == "rust":
                return f"({a}.len() as i64)"
            if self.target == "php":
                return f"strlen({a})" if at == STRING_TYPE else f"count({a})"
            if self.target == "kotlin":
                return f"{a}.length" if at == STRING_TYPE else f"{a}.size"

        if fn == "abs" and len(args) == 1:
            a = args[0]
            return {
                "python": f"abs({a})",
                "js": f"Math.abs({a})",
                "ts": f"Math.abs({a})",
                "java": f"Math.abs({a})",
                "csharp": f"Math.Abs({a})",
                "go": f"math.Abs(float64({a}))",
                "cpp": f"std::abs({a})",
                "rust": f"({a}).abs()",
                "php": f"abs({a})",
                "kotlin": f"kotlin.math.abs({a})",
            }[self.target]

        if fn in ("min", "max") and len(args) >= 1:
            if self.target in ("python", "php"):
                return f"{fn}({joined})"
            if self.target in ("js", "ts", "java"):
                return f"Math.{fn}({joined})"
            if self.target == "csharp":
                return f"Math.{fn.capitalize()}({joined})"
            if self.target == "go":
                return f"{fn}({joined})"
            if self.target == "cpp":
                return f"std::{fn}({joined})"
            if self.target == "rust":
                return f"({args[0]}).{fn}({args[1]})" if len(args) >= 2 else f"{args[0]}"
            if self.target == "kotlin":
                return f"kotlin.math.{fn}({joined})"

        if fn in ("floor", "ceil", "sqrt", "round") and len(args) == 1:
            a = args[0]
            if self.target == "python":
                if fn != "round":
                    self._py_extra_imports.add("import math")
                    return f"math.{fn}({a})"
                return f"round({a})"
            if self.target in ("js", "ts"):
                return f"Math.{fn}({a})"
            if self.target == "java":
                return f"Math.{fn}({a})"
            if self.target == "csharp":
                cs_fn = {"floor": "Floor", "ceil": "Ceiling", "sqrt": "Sqrt", "round": "Round"}[fn]
                return f"Math.{cs_fn}({a})"
            if self.target == "go":
                go_fn = {"floor": "Floor", "ceil": "Ceil", "sqrt": "Sqrt", "round": "Round"}[fn]
                return f"math.{go_fn}(float64({a}))"
            if self.target == "cpp":
                return f"std::{fn}({a})"
            if self.target == "rust":
                return f"({a} as f64).{fn}()"
            if self.target == "php":
                return f"{fn}({a})"
            if self.target == "kotlin":
                return f"Math.{fn}({a}.toDouble())"

        if fn == "pow" and len(args) == 2:
            return self._render_binop(BinOp(expr.args[0], "**", expr.args[1], lineno=expr.lineno))

        if fn == "int" and len(args) == 1:
            a, at = args[0], arg_types[0]
            if self.target == "python":
                return f"int({a})"
            if self.target in ("js", "ts"):
                return f"parseInt({a}, 10)" if at == STRING_TYPE else f"Math.trunc({a})"
            if self.target == "java":
                return f"Integer.parseInt({a})" if at == STRING_TYPE else f"((int) ({a}))"
            if self.target == "csharp":
                return f"int.Parse({a})" if at == STRING_TYPE else f"((int) ({a}))"
            if self.target == "go":
                return f"func() int {{ v, _ := strconv.Atoi({a}); return v }}()" if at == STRING_TYPE else f"int({a})"
            if self.target == "cpp":
                return f"std::stoi({a})" if at == STRING_TYPE else f"static_cast<int>({a})"
            if self.target == "rust":
                return f"{a}.parse::<i64>().unwrap()" if at == STRING_TYPE else f"({a} as i64)"
            if self.target == "php":
                return f"intval({a})"
            if self.target == "kotlin":
                return f"{a}.toInt()"

        if fn == "float" and len(args) == 1:
            a, at = args[0], arg_types[0]
            if self.target == "python":
                return f"float({a})"
            if self.target in ("js", "ts"):
                return f"Number({a})"
            if self.target == "java":
                return f"Double.parseDouble({a})" if at == STRING_TYPE else f"((double) ({a}))"
            if self.target == "csharp":
                return f"double.Parse({a})" if at == STRING_TYPE else f"((double) ({a}))"
            if self.target == "go":
                return f"func() float64 {{ v, _ := strconv.ParseFloat({a}, 64); return v }}()" if at == STRING_TYPE else f"float64({a})"
            if self.target == "cpp":
                return f"std::stod({a})" if at == STRING_TYPE else f"static_cast<double>({a})"
            if self.target == "rust":
                return f"{a}.parse::<f64>().unwrap()" if at == STRING_TYPE else f"({a} as f64)"
            if self.target == "php":
                return f"floatval({a})"
            if self.target == "kotlin":
                return f"{a}.toDouble()"

        if fn == "str" and len(args) == 1:
            a, at = args[0], arg_types[0]
            if self.target == "python":
                return f"str({a})"
            if self.target in ("js", "ts"):
                return f"String({a})"
            if self.target == "java":
                return f"String.valueOf({a})"
            if self.target == "csharp":
                return f"({a}).ToString()"
            if self.target == "go":
                return f"fmt.Sprint({a})"
            if self.target == "cpp":
                return a if at == STRING_TYPE else f"std::to_string({a})"
            if self.target == "rust":
                return f"({a}).to_string()"
            if self.target == "php":
                return f"strval({a})"
            if self.target == "kotlin":
                return f"({a}).toString()"

        if fn == "sum" and len(args) == 1:
            a = args[0]
            if self.target == "python":
                return f"sum({a})"
            if self.target in ("js", "ts"):
                return f"{a}.reduce((_acc, _v) => _acc + _v, 0)"
            if self.target == "csharp":
                return f"{a}.Sum()"
            if self.target == "kotlin":
                return f"{a}.sum()"
            if self.target == "php":
                return f"array_sum({a})"
            if self.target == "rust":
                return f"{a}.iter().sum::<i64>()"

        return f"{fn}({joined})"

    def _render_method_call(self, expr: MethodCall) -> str:
        target_s = self._render_expr(expr.target)
        tt = self._expr_type(expr.target)
        args = [self._render_expr(a) for a in expr.args]
        joined = ", ".join(args)
        m = expr.method

        # Smart JS -> Python stdlib mappings
        if self.target == "python":
            if isinstance(expr.target, Var) and expr.target.name == "JSON":
                self._py_extra_imports.add("import json")
                if m == "stringify":
                    return f"json.dumps({joined})"
                if m == "parse":
                    return f"json.loads({joined})"
            if isinstance(expr.target, Var) and expr.target.name == "Buffer" and m == "from" and args:
                return f"str({args[0]}).encode('utf-8')"
            if isinstance(expr.target, Var) and expr.target.name == "Date" and m == "now":
                self._py_extra_imports.add("import time")
                return "int(time.time() * 1000)"
            if m == "toISOString" and not args:
                return f"{target_s}.isoformat()"
            if isinstance(expr.target, RegexLit) and m == "test" and len(args) == 1:
                return f"bool({target_s}.search({args[0]}))"
            if m == "replace" and len(expr.args) == 2 and isinstance(expr.args[0], RegexLit):
                self._py_extra_imports.add("import re")
                return f"re.sub({args[0]}, {args[1]}, {target_s})"
            if m == "slice":
                s_arg = args[0] if len(args) >= 1 else ""
                e_arg = args[1] if len(args) >= 2 else ""
                return f"{target_s}[{s_arg}:{e_arg}]"
            if m == "map" and len(args) == 1:
                return f"list(map({args[0]}, {target_s}))"
            if m == "filter" and len(args) == 1:
                return f"list(filter({args[0]}, {target_s}))"
            if m == "reduce" and len(args) in (1, 2):
                self._py_extra_imports.add("from functools import reduce")
                if len(args) == 2:
                    return f"reduce({args[0]}, {target_s}, {args[1]})"
                return f"reduce({args[0]}, {target_s})"
            if m == "find" and len(args) == 1:
                return f"next((_x for _x in {target_s} if ({args[0]})(_x)), None)"
            if m == "some" and len(args) == 1:
                return f"any(({args[0]})(_x) for _x in {target_s})"
            if m == "every" and len(args) == 1:
                return f"all(({args[0]})(_x) for _x in {target_s})"
            if keyword.iskeyword(m):
                return f'getattr({target_s}, "{m}")({joined})'

        if m == "get_or_default" and len(args) == 2:
            k_s, d_s = args
            if self.target == "python":
                return f"{target_s}.get({k_s}, {d_s})"
            if self.target in ("js", "ts", "php"):
                return f"({target_s}[{k_s}] ?? {d_s})"
            if self.target in ("java", "kotlin"):
                return f"{target_s}.getOrDefault({k_s}, {d_s})"
            if self.target == "csharp":
                return f"{target_s}.GetValueOrDefault({k_s}, {d_s})"
            return f"{target_s}[{k_s}]"

        # User-defined class methods must NEVER be rewritten as builtin collection/string helpers
        is_user_class = isinstance(tt, ClassType) and tt.name in self.analysis.class_field_types

        # Normalized collection & string methods
        if not is_user_class and (m == "push" or (m == "add" and isinstance(tt, ListType))) and len(args) == 1:
            a = args[0]
            if self.target == "python":
                return f"{target_s}.append({a})"
            if self.target in ("js", "ts", "rust"):
                if self.target == "rust" and isinstance(tt, ListType) and tt.element == STRING_TYPE and isinstance(expr.args[0], Literal):
                    a = f"({a}).to_string()"
                return f"{target_s}.push({a})"
            if self.target in ("java", "kotlin"):
                return f"{target_s}.add({a})"
            if self.target == "csharp":
                return f"{target_s}.Add({a})"
            if self.target == "go":
                return f"{target_s} = append({target_s}, {a})"
            if self.target == "cpp":
                return f"{target_s}.push_back({a})"
            if self.target == "php":
                return f"array_push({target_s}, {a})"

        if m == "pop" and not args:
            if self.target in ("python", "js", "ts"):
                return f"{target_s}.pop()"
            if self.target == "java":
                return f"{target_s}.remove({target_s}.size() - 1)"
            if self.target == "csharp":
                return f"{target_s}.RemoveAt({target_s}.Count - 1)"
            if self.target == "cpp":
                return f"{target_s}.pop_back()"
            if self.target == "rust":
                return f"{target_s}.pop().unwrap()"
            if self.target == "php":
                return f"array_pop({target_s})"
            if self.target == "kotlin":
                return f"{target_s}.removeAt({target_s}.lastIndex)"

        if m == "upper" and not args:
            return {
                "python": f"{target_s}.upper()",
                "js": f"{target_s}.toUpperCase()",
                "ts": f"{target_s}.toUpperCase()",
                "java": f"{target_s}.toUpperCase()",
                "csharp": f"{target_s}.ToUpper()",
                "go": f"strings.ToUpper({target_s})",
                "cpp": f"_str_upper({target_s})",
                "rust": f"{target_s}.to_uppercase()",
                "php": f"strtoupper({target_s})",
                "kotlin": f"{target_s}.uppercase()",
            }[self.target]

        if m == "lower" and not args:
            return {
                "python": f"{target_s}.lower()",
                "js": f"{target_s}.toLowerCase()",
                "ts": f"{target_s}.toLowerCase()",
                "java": f"{target_s}.toLowerCase()",
                "csharp": f"{target_s}.ToLower()",
                "go": f"strings.ToLower({target_s})",
                "cpp": f"_str_lower({target_s})",
                "rust": f"{target_s}.to_lowercase()",
                "php": f"strtolower({target_s})",
                "kotlin": f"{target_s}.lowercase()",
            }[self.target]

        if m == "trim" and not args:
            return {
                "python": f"{target_s}.strip()",
                "js": f"{target_s}.trim()",
                "ts": f"{target_s}.trim()",
                "java": f"{target_s}.trim()",
                "csharp": f"{target_s}.Trim()",
                "go": f"strings.TrimSpace({target_s})",
                "cpp": f"_str_trim({target_s})",
                "rust": f"{target_s}.trim().to_string()",
                "php": f"trim({target_s})",
                "kotlin": f"{target_s}.trim()",
            }[self.target]

        if m == "contains" and len(args) == 1:
            a = args[0]
            if self.target == "python":
                return f"({a} in {target_s})"
            if self.target in ("js", "ts"):
                return f"{target_s}.includes({a})"
            if self.target == "java":
                return f"{target_s}.contains({a})"
            if self.target == "csharp":
                return f"{target_s}.Contains({a})"
            if self.target == "go":
                return f"strings.Contains({target_s}, {a})" if tt == STRING_TYPE else f"slices.Contains({target_s}, {a})"
            if self.target == "cpp":
                return f"({target_s}.find({a}) != std::string::npos)"
            if self.target == "rust":
                return f"{target_s}.contains(&{a})"
            if self.target == "php":
                return f"str_contains({target_s}, {a})" if tt == STRING_TYPE else f"in_array({a}, {target_s}, true)"
            if self.target == "kotlin":
                return f"({a} in {target_s})"

        if m == "starts_with" and len(args) == 1:
            a = args[0]
            return {
                "python": f"{target_s}.startswith({a})",
                "js": f"{target_s}.startsWith({a})",
                "ts": f"{target_s}.startsWith({a})",
                "java": f"{target_s}.startsWith({a})",
                "csharp": f"{target_s}.StartsWith({a})",
                "go": f"strings.HasPrefix({target_s}, {a})",
                "cpp": f"({target_s}.rfind({a}, 0) == 0)",
                "rust": f"{target_s}.starts_with(&{a})",
                "php": f"str_starts_with({target_s}, {a})",
                "kotlin": f"{target_s}.startsWith({a})",
            }[self.target]

        if m == "ends_with" and len(args) == 1:
            a = args[0]
            return {
                "python": f"{target_s}.endswith({a})",
                "js": f"{target_s}.endsWith({a})",
                "ts": f"{target_s}.endsWith({a})",
                "java": f"{target_s}.endsWith({a})",
                "csharp": f"{target_s}.EndsWith({a})",
                "go": f"strings.HasSuffix({target_s}, {a})",
                "cpp": f"({target_s}.size() >= ({a}).size() && {target_s}.compare({target_s}.size() - ({a}).size(), ({a}).size(), {a}) == 0)",
                "rust": f"{target_s}.ends_with(&{a})",
                "php": f"str_ends_with({target_s}, {a})",
                "kotlin": f"{target_s}.endsWith({a})",
            }[self.target]

        if m == "split" and len(args) == 1:
            a = args[0]
            return {
                "python": f"{target_s}.split({a})",
                "js": f"{target_s}.split({a})",
                "ts": f"{target_s}.split({a})",
                "java": f"new ArrayList<>(Arrays.asList({target_s}.split({a})))",
                "csharp": f"new List<string>({target_s}.Split({a}))",
                "go": f"strings.Split({target_s}, {a})",
                "cpp": f"{target_s}",
                "rust": f"{target_s}.split({a}).map(|s| s.to_string()).collect::<Vec<String>>()",
                "php": f"explode({a}, {target_s})",
                "kotlin": f"{target_s}.split({a}).toMutableList()",
            }[self.target]

        if m == "sort" and not args:
            return {
                "python": f"{target_s}.sort()",
                "js": f"{target_s}.sort((a, b) => a - b)",
                "ts": f"{target_s}.sort((a, b) => a - b)",
                "java": f"Collections.sort({target_s})",
                "csharp": f"{target_s}.Sort()",
                "go": f"sort.Ints({target_s})",
                "cpp": f"std::sort({target_s}.begin(), {target_s}.end())",
                "rust": f"{target_s}.sort()",
                "php": f"sort({target_s})",
                "kotlin": f"{target_s}.sort()",
            }[self.target]

        if m == "reverse" and not args:
            return {
                "python": f"{target_s}.reverse()",
                "js": f"{target_s}.reverse()",
                "ts": f"{target_s}.reverse()",
                "java": f"Collections.reverse({target_s})",
                "csharp": f"{target_s}.Reverse()",
                "go": f"// reverse {target_s}",
                "cpp": f"std::reverse({target_s}.begin(), {target_s}.end())",
                "rust": f"{target_s}.reverse()",
                "php": f"{target_s} = array_reverse({target_s})",
                "kotlin": f"{target_s}.reverse()",
            }[self.target]

        if self.target == "php":
            return f"{target_s}->{m}({joined})"
        if self.target == "cpp" and isinstance(expr.target, Var) and expr.target.name == "self":
            return f"this->{m}({joined})"
        return f"{target_s}.{m}({joined})"

    @staticmethod
    def _const_int(expr: Expr | None) -> int | None:
        if expr is None:
            return None
        if isinstance(expr, Literal) and isinstance(expr.value, int) and not isinstance(expr.value, bool):
            return expr.value
        if (
            isinstance(expr, UnaryOp)
            and expr.op == "-"
            and isinstance(expr.operand, Literal)
            and isinstance(expr.operand.value, int)
        ):
            return -expr.operand.value
        return None
