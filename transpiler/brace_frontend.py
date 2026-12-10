"""Recursive-descent parser for JS, TS, Java, C#, Go, C++, Rust, PHP, Kotlin -> IR."""

from __future__ import annotations

from transpiler.errors import ConversionError, SOURCE_LANGUAGES
from transpiler.ir import (
    BOOL_TYPE,
    FLOAT_TYPE,
    INT_TYPE,
    STRING_TYPE,
    UNKNOWN_TYPE,
    VOID_TYPE,
    Assign,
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
)
from transpiler.lexer import Token, tokenize


_PRIMITIVE_TYPE_NAMES: dict[str, IRType] = {
    # int
    "int": INT_TYPE,
    "long": INT_TYPE,
    "short": INT_TYPE,
    "byte": INT_TYPE,
    "i8": INT_TYPE,
    "i16": INT_TYPE,
    "i32": INT_TYPE,
    "i64": INT_TYPE,
    "isize": INT_TYPE,
    "u8": INT_TYPE,
    "u16": INT_TYPE,
    "u32": INT_TYPE,
    "u64": INT_TYPE,
    "usize": INT_TYPE,
    "int8": INT_TYPE,
    "int16": INT_TYPE,
    "int32": INT_TYPE,
    "int64": INT_TYPE,
    "Int": INT_TYPE,
    "Long": INT_TYPE,
    "Integer": INT_TYPE,
    "size_t": INT_TYPE,
    "int64_t": INT_TYPE,
    "int32_t": INT_TYPE,
    # float
    "float": FLOAT_TYPE,
    "double": FLOAT_TYPE,
    "f32": FLOAT_TYPE,
    "f64": FLOAT_TYPE,
    "float32": FLOAT_TYPE,
    "float64": FLOAT_TYPE,
    "Float": FLOAT_TYPE,
    "Double": FLOAT_TYPE,
    "number": FLOAT_TYPE,
    # string
    "string": STRING_TYPE,
    "String": STRING_TYPE,
    "str": STRING_TYPE,
    "char": STRING_TYPE,
    # bool
    "bool": BOOL_TYPE,
    "boolean": BOOL_TYPE,
    "Boolean": BOOL_TYPE,
    # void
    "void": VOID_TYPE,
    "Unit": VOID_TYPE,
    # dynamic / inferred
    "var": UNKNOWN_TYPE,
    "auto": UNKNOWN_TYPE,
    "any": UNKNOWN_TYPE,
    "Object": UNKNOWN_TYPE,
    "object": UNKNOWN_TYPE,
}

_MODIFIERS = frozenset(
    {
        "public",
        "private",
        "protected",
        "static",
        "final",
        "readonly",
        "const",
        "inline",
        "virtual",
        "override",
        "export",
        "async",
        "pub",
        "mut",
        "open",
        "data",
        "unsigned",
        "signed",
    }
)

_METHOD_NORMALIZATION = {
    "push": "push",
    "push_back": "push",
    "Add": "push",
    "append": "push",
    "pop": "pop",
    "pop_back": "pop",
    "toUpperCase": "upper",
    "ToUpper": "upper",
    "to_uppercase": "upper",
    "uppercase": "upper",
    "toLowerCase": "lower",
    "ToLower": "lower",
    "to_lowercase": "lower",
    "lowercase": "lower",
    "trim": "trim",
    "Trim": "trim",
    "includes": "contains",
    "contains": "contains",
    "Contains": "contains",
    "startsWith": "starts_with",
    "StartsWith": "starts_with",
    "starts_with": "starts_with",
    "endsWith": "ends_with",
    "EndsWith": "ends_with",
    "ends_with": "ends_with",
    "replace": "replace",
    "Replace": "replace",
    "split": "split",
    "Split": "split",
    "join": "join",
    "sort": "sort",
    "Sort": "sort",
    "reverse": "reverse",
    "Reverse": "reverse",
    "indexOf": "index_of",
    "IndexOf": "index_of",
    "containsKey": "contains_key",
    "ContainsKey": "contains_key",
    "contains_key": "contains_key",
}


class BraceParser:
    def __init__(self, source: str, language: str) -> None:
        self.language = language
        self.tokens = tokenize(source, language)
        self.pos = 0
        self.classes: dict[str, ClassDef] = {}
        self.enums: list[EnumDef] = []
        self.functions: list[FuncDef] = []
        self.statements: list[Stmt] = []
        self.type_aliases: dict[str, IRType] = {}
        self._in_class: str | None = None

    # ------------------------------------------------------------------
    # Token navigation helpers
    # ------------------------------------------------------------------

    def _skip_newlines(self) -> None:
        while self.pos < len(self.tokens) and self.tokens[self.pos].kind == "NEWLINE":
            self.pos += 1

    def _peek(self, offset: int = 0, skip_nl: bool = True) -> Token:
        idx = self.pos
        seen = 0
        while idx < len(self.tokens):
            tok = self.tokens[idx]
            if skip_nl and tok.kind == "NEWLINE":
                idx += 1
                continue
            if seen == offset:
                return tok
            seen += 1
            idx += 1
        return self.tokens[-1]

    def _peek_raw(self) -> Token:
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return self.tokens[-1]

    def _advance(self, skip_nl: bool = True) -> Token:
        if skip_nl:
            self._skip_newlines()
        tok = self.tokens[self.pos]
        if tok.kind != "EOF":
            self.pos += 1
        return tok

    def _match(self, kind: str, value: str | None = None) -> Token | None:
        tok = self._peek()
        if tok.kind == kind and (value is None or tok.value == value):
            return self._advance()
        return None

    def _expect(self, kind: str, value: str | None = None) -> Token:
        tok = self._peek()
        if tok.kind == kind and (value is None or tok.value == value):
            return self._advance()
        expected = repr(value) if value is not None else kind
        raise ConversionError(
            f"Expected {expected} at line {tok.line}, got {tok.value or tok.kind!r}."
        )

    def _consume_semicolon_or_newline(self) -> None:
        while self.pos < len(self.tokens):
            tok = self.tokens[self.pos]
            if tok.kind == "PUNC" and tok.value == ";":
                self.pos += 1
                return
            if tok.kind == "NEWLINE":
                self.pos += 1
                return
            if tok.kind in ("EOF",) or (tok.kind == "PUNC" and tok.value == "}"):
                return
            return

    def _at_stmt_end(self) -> bool:
        tok = self._peek_raw()
        if tok.kind in ("NEWLINE", "EOF"):
            return True
        if tok.kind == "PUNC" and tok.value in (";", "}"):
            return True
        return False

    def _save(self) -> int:
        return self.pos

    def _restore(self, pos: int) -> None:
        self.pos = pos

    # ------------------------------------------------------------------
    # Top-level parsing
    # ------------------------------------------------------------------

    def parse(self) -> Program:
        while self._peek().kind != "EOF":
            tok = self._peek()
            if tok.kind == "PUNC" and tok.value == ";":
                self._advance()
                continue

            # Ignorable top-level boilerplate
            if self._try_skip_boilerplate():
                continue

            # Enum declarations (TS / Java / C# / C++ / Kotlin / Rust)
            if self._looks_like_enum():
                self.enums.append(self._parse_enum())
                continue

            # Class / struct declarations
            if self._looks_like_class():
                self._parse_class_or_wrapper()
                continue

            # Go struct: type Name struct { ... }
            if (
                self.language == "go"
                and tok.kind == "IDENT"
                and tok.value == "type"
                and self._peek(2).value == "struct"
            ):
                self._parse_go_struct()
                continue

            # Rust impl Name { ... }
            if self.language == "rust" and tok.kind == "IDENT" and tok.value == "impl":
                self._parse_rust_impl()
                continue

            # Go receiver method: func (r *Name) method(...)
            if (
                self.language == "go"
                and tok.kind == "IDENT"
                and tok.value == "func"
                and self._peek(1).value == "("
            ):
                self._parse_go_receiver_method()
                continue

            # Top-level function declarations
            if self._looks_like_function():
                fn = self._parse_function()
                if fn.name == "main" and not fn.params:
                    self._unwrap_main_body(fn.body)
                elif (
                    self.language == "go"
                    and fn.name.startswith("New")
                    and fn.name[3:] in self.classes
                ):
                    cls = self.classes[fn.name[3:]]
                    ctor_body = [
                        s
                        for s in fn.body
                        if not (
                            (isinstance(s, VarDecl) and s.name == "self" and isinstance(s.value, NewObj))
                            or (isinstance(s, Return) and isinstance(s.value, Var) and s.value.name == "self")
                        )
                    ]
                    cls.constructor = FuncDef("__init__", fn.params, VOID_TYPE, ctor_body, lineno=fn.lineno)
                else:
                    self.functions.append(fn)
                continue

            # Top-level statement
            self.statements.extend(self._parse_statement())

        return Program(
            classes=list(self.classes.values()),
            enums=self.enums,
            functions=self.functions,
            statements=self.statements,
        )

    def _unwrap_main_body(self, body: list[Stmt]) -> None:
        # Strip trailing `return 0;` in C/C++ main()
        if (
            self.language == "cpp"
            and body
            and isinstance(body[-1], Return)
            and isinstance(body[-1].value, Literal)
            and body[-1].value.value == 0
        ):
            body = body[:-1]
        self.statements.extend(body)

    def _try_skip_boilerplate(self) -> bool:
        tok = self._peek()
        if tok.kind != "IDENT":
            return False

        # package main / package foo;
        if tok.value == "package":
            self._advance()
            while not self._at_stmt_end():
                self._advance(skip_nl=False)
            self._consume_semicolon_or_newline()
            return True

        # ES6 export modifier: `export default ...` or `export function/class/const/interface/type/enum`
        if self.language in ("js", "ts") and tok.value == "export":
            self._advance()
            self._match("IDENT", "default")
            return True

        # TS interface / type alias declarations (erased cleanly)
        if self.language == "ts" and tok.value == "interface":
            self._advance()
            while self._peek().kind != "EOF" and self._peek().value != "{":
                self._advance()
            if self._peek().value == "{":
                self._skip_balanced("{", "}")
            return True

        if self.language == "ts" and tok.value == "type" and self._peek(1).kind == "IDENT" and self._peek(2).value in ("=", "<"):
            self._advance()
            while not self._at_stmt_end():
                if self._peek_raw().value == "{":
                    self._skip_balanced("{", "}")
                else:
                    self._advance(skip_nl=False)
            self._consume_semicolon_or_newline()
            return True

        # import ... or import (...)
        if tok.value == "import":
            if self.language in ("js", "ts"):
                imp = self._parse_es_import()
                if imp is not None:
                    self.statements.append(imp)
                return True
            self._advance()
            if self._match("PUNC", "("):
                while self._peek().kind != "EOF" and self._peek().value != ")":
                    self._advance()
                self._expect("PUNC", ")")
            else:
                while not self._at_stmt_end():
                    self._advance(skip_nl=False)
            self._consume_semicolon_or_newline()
            return True

        # C++ `using ll = long long;` / `typedef long long ll;`
        if self.language == "cpp" and tok.value == "using" and self._peek(1).kind == "IDENT" and self._peek(2).value == "=":
            self._advance()  # using
            alias = self._expect("IDENT").value
            self._expect("OP", "=")
            aliased_type = self._parse_type()
            self.type_aliases[alias] = aliased_type
            self._consume_semicolon_or_newline()
            return True

        if self.language == "cpp" and tok.value == "typedef":
            self._advance()
            aliased_type = self._parse_type()
            alias = self._expect("IDENT").value
            self.type_aliases[alias] = aliased_type
            self._consume_semicolon_or_newline()
            return True

        # using System; / using namespace std; / use std::collections::HashMap;
        if tok.value in ("using", "use", "namespace"):
            self._advance()
            while not self._at_stmt_end():
                self._advance(skip_nl=False)
            self._consume_semicolon_or_newline()
            return True

        return False

    def _parse_es_import(self) -> ImportStmt | None:
        tok = self._expect("IDENT", "import")
        # Side-effect import: `import 'mod';`
        if self._peek().kind == "STRING":
            mod = self._advance().value
            self._consume_semicolon_or_newline()
            return ImportStmt(module=mod, lineno=tok.line)
        alias: str | None = None
        names: list[tuple[str, str | None]] = []
        if self._match("OP", "*"):
            self._expect("IDENT", "as")
            alias = self._expect("IDENT").value
        elif self._peek().value == "{":
            self._advance()
            while self._peek().kind != "EOF" and self._peek().value != "}":
                orig = self._expect("IDENT").value
                loc = self._expect("IDENT").value if self._match("IDENT", "as") else None
                names.append((orig, loc))
                if not self._match("PUNC", ","):
                    break
            self._expect("PUNC", "}")
        elif self._peek().kind == "IDENT":
            alias = self._advance().value
            if self._match("PUNC", ",") and self._match("PUNC", "{"):
                while self._peek().kind != "EOF" and self._peek().value != "}":
                    orig = self._expect("IDENT").value
                    loc = self._expect("IDENT").value if self._match("IDENT", "as") else None
                    names.append((orig, loc))
                    if not self._match("PUNC", ","):
                        break
                self._expect("PUNC", "}")
        self._expect("IDENT", "from")
        mod = self._expect("STRING").value
        self._consume_semicolon_or_newline()
        return ImportStmt(module=mod, alias=alias, names=names, lineno=tok.line)

    def _looks_like_enum(self) -> bool:
        saved = self._save()
        try:
            while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
                self._advance()
            return self._peek().kind == "IDENT" and self._peek().value == "enum"
        finally:
            self._restore(saved)

    def _parse_enum(self) -> EnumDef:
        start_line = self._peek().line
        while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
            self._advance()
        self._expect("IDENT", "enum")
        self._match("IDENT", "class")  # C++ `enum class` / Kotlin `enum class`
        name = self._expect("IDENT").value
        self._expect("PUNC", "{")
        members: list[tuple[str, Expr | None]] = []
        while self._peek().kind != "EOF" and self._peek().value != "}":
            m_name = self._expect("IDENT").value
            val = self._parse_expr() if self._match("OP", "=") else None
            members.append((m_name, val))
            if not self._match("PUNC", ","):
                self._match("PUNC", ";")
                if self._peek().value == "}":
                    break
        self._expect("PUNC", "}")
        self._match("PUNC", ";")
        return EnumDef(name=name, members=members, lineno=start_line)

    # ------------------------------------------------------------------
    # Classes / Structs
    # ------------------------------------------------------------------

    def _looks_like_class(self) -> bool:
        saved = self._save()
        try:
            while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
                self._advance()
            return self._peek().kind == "IDENT" and self._peek().value in ("class", "struct")
        finally:
            self._restore(saved)

    def _parse_class_or_wrapper(self) -> None:
        start_line = self._peek().line
        while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
            self._advance()
        self._advance()  # class / struct
        name = self._expect("IDENT").value

        # Kotlin primary constructor: class Point(var x: Int, var y: Int)
        primary_fields: list[FieldDef] = []
        primary_ctor: FuncDef | None = None
        if self.language == "kotlin" and self._match("PUNC", "("):
            ctor_params: list[Param] = []
            ctor_body: list[Stmt] = []
            while self._peek().value != ")":
                self._match("IDENT", "val") or self._match("IDENT", "var")
                p_name = self._expect("IDENT").value
                p_type: IRType | None = None
                if self._match("OP", ":"):
                    p_type = self._parse_type()
                default: Expr | None = None
                if self._match("OP", "="):
                    default = self._parse_expr()
                ctor_params.append(Param(p_name, p_type, default))
                primary_fields.append(FieldDef(p_name, p_type, default))
                ctor_body.append(
                    Assign(
                        target=Attr(Var("self", lineno=start_line), p_name, lineno=start_line),
                        value=Var(p_name, lineno=start_line),
                        lineno=start_line,
                    )
                )
                if not self._match("PUNC", ","):
                    break
            self._expect("PUNC", ")")
            primary_ctor = FuncDef("__init__", ctor_params, VOID_TYPE, ctor_body, lineno=start_line)

        # Capture optional `: Base` or `extends Base`
        base_name: str | None = None
        if self._peek().value in (":", "extends", "implements"):
            kw = self._advance().value
            if kw in (":", "extends"):
                # C++ `public Base`
                self._match("IDENT", "public") or self._match("IDENT", "private") or self._match("IDENT", "protected")
                if self._peek().kind == "IDENT":
                    base_name = self._advance().value
            while self._peek().kind != "EOF" and self._peek().value not in ("{", ";"):
                self._advance()

        if not self._match("PUNC", "{"):
            # Kotlin data class without body
            if primary_ctor is not None:
                self.classes[name] = ClassDef(
                    name=name, fields=primary_fields, constructor=primary_ctor, methods=[], lineno=start_line
                )
            self._match("PUNC", ";")
            return

        # Rust struct { field: Type, ... }
        if self.language == "rust":
            fields: list[FieldDef] = []
            while self._peek().kind != "EOF" and self._peek().value != "}":
                self._match("IDENT", "pub")
                fname = self._expect("IDENT").value
                self._expect("OP", ":")
                ftype = self._parse_type()
                fields.append(FieldDef(fname, ftype))
                self._match("PUNC", ",")
            self._expect("PUNC", "}")
            self.classes[name] = ClassDef(name=name, fields=fields, lineno=start_line)
            return

        fields = list(primary_fields)
        constructor = primary_ctor
        methods: list[FuncDef] = []
        has_main = False
        main_body: list[Stmt] = []
        static_helpers: list[FuncDef] = []

        prev_class = self._in_class
        self._in_class = name
        try:
            while self._peek().kind != "EOF" and self._peek().value != "}":
                tok = self._peek()
                if tok.kind == "PUNC" and tok.value == ";":
                    self._advance()
                    continue
                # C++ visibility labels: public:, private:, protected:
                if (
                    self.language == "cpp"
                    and tok.kind == "IDENT"
                    and tok.value in ("public", "private", "protected")
                    and self._peek(1).value == ":"
                ):
                    self._advance()
                    self._advance()
                    continue

                if self._looks_like_class_method(name):
                    is_static = self._peek_has_modifier("static")
                    fn = self._parse_function(class_name=name)
                    if fn.name.lower() == "main" and (
                        not fn.params
                        or (len(fn.params) == 1 and fn.params[0].name in ("args", "argv"))
                    ):
                        has_main = True
                        main_body = fn.body
                    elif fn.name in ("constructor", "__construct", name):
                        fn.name = "__init__"
                        constructor = fn
                    elif is_static and name in ("Main", "Program"):
                        static_helpers.append(fn)
                    else:
                        methods.append(fn)
                    continue

                # Field declaration inside class
                field_def = self._parse_class_field()
                if field_def is not None:
                    fields.append(field_def)
                    continue

                raise ConversionError(
                    f"Unsupported class member at line {tok.line}: {tok.value!r}."
                )
        finally:
            self._in_class = prev_class

        self._expect("PUNC", "}")
        self._match("PUNC", ";")  # C++ class ends with ;

        if has_main and not fields and not methods and constructor is None:
            self.functions.extend(static_helpers)
            self._unwrap_main_body(main_body)
            return

        # Infer missing fields from constructor `self.x = ...`
        known_fields = {f.name for f in fields}
        if constructor is not None:
            for stmt in constructor.body:
                if (
                    isinstance(stmt, Assign)
                    and isinstance(stmt.target, Attr)
                    and isinstance(stmt.target.target, Var)
                    and stmt.target.target.name == "self"
                    and stmt.target.name not in known_fields
                ):
                    hint = next(
                        (
                            p.type_hint
                            for p in constructor.params
                            if isinstance(stmt.value, Var) and p.name == stmt.value.name
                        ),
                        None,
                    )
                    fields.append(FieldDef(stmt.target.name, hint))
                    known_fields.add(stmt.target.name)

        self.classes[name] = ClassDef(
            name=name,
            fields=fields,
            constructor=constructor,
            methods=methods,
            lineno=start_line,
            base=base_name,
        )
        if has_main:
            self.functions.extend(static_helpers)
            self._unwrap_main_body(main_body)

    def _parse_go_struct(self) -> None:
        start_line = self._peek().line
        self._expect("IDENT", "type")
        name = self._expect("IDENT").value
        self._expect("IDENT", "struct")
        self._expect("PUNC", "{")
        fields: list[FieldDef] = []
        while self._peek().kind != "EOF" and self._peek().value != "}":
            fname = self._expect("IDENT").value
            ftype = self._parse_type()
            fields.append(FieldDef(fname, ftype))
            self._consume_semicolon_or_newline()
        self._expect("PUNC", "}")
        self.classes[name] = ClassDef(name=name, fields=fields, lineno=start_line)

    def _parse_go_receiver_method(self) -> None:
        start_line = self._peek().line
        self._expect("IDENT", "func")
        self._expect("PUNC", "(")
        recv_name = self._expect("IDENT").value
        self._match("OP", "*")
        class_name = self._expect("IDENT").value
        self._expect("PUNC", ")")
        method_name = self._expect("IDENT").value
        params = self._parse_param_list()
        ret_type: IRType | None = None
        if self._peek().value != "{":
            ret_type = self._parse_type()
        body = self._parse_block()
        body = [_rename_var_in_stmt(s, recv_name, "self") for s in body]
        fn = FuncDef(method_name, params, ret_type, body, lineno=start_line)
        cls = self.classes.setdefault(class_name, ClassDef(name=class_name, lineno=start_line))
        cls.methods.append(fn)

    def _parse_rust_impl(self) -> None:
        start_line = self._peek().line
        self._expect("IDENT", "impl")
        class_name = self._expect("IDENT").value
        self._expect("PUNC", "{")
        cls = self.classes.setdefault(class_name, ClassDef(name=class_name, lineno=start_line))
        prev_class = self._in_class
        self._in_class = class_name
        try:
            while self._peek().kind != "EOF" and self._peek().value != "}":
                fn = self._parse_function(class_name=class_name)
                if fn.name == "new":
                    fn.name = "__init__"
                    fn.return_type = VOID_TYPE
                    # Pattern A: `fn new(...) { Self { x: start } }`
                    if fn.body and isinstance(fn.body[-1], Return) and isinstance(fn.body[-1].value, NewObj):
                        new_obj = fn.body.pop().value
                        assert isinstance(new_obj, NewObj)
                        for fld, arg_val in zip(cls.fields, new_obj.args):
                            fn.body.append(
                                Assign(
                                    target=Attr(Var("self", lineno=fn.lineno), fld.name, lineno=fn.lineno),
                                    value=arg_val,
                                    lineno=fn.lineno,
                                )
                            )
                    else:
                        # Pattern B: `let mut this = Self { ... }; this.x = start; this`
                        fn.body = [
                            s
                            for s in fn.body
                            if not (
                                (isinstance(s, VarDecl) and s.name in ("this", "self") and isinstance(s.value, NewObj))
                                or (isinstance(s, Return) and isinstance(s.value, Var) and s.value.name in ("this", "self"))
                                or (isinstance(s, ExprStmt) and isinstance(s.expr, Var) and s.expr.name in ("this", "self"))
                            )
                        ]
                    cls.constructor = fn
                else:
                    cls.methods.append(fn)
        finally:
            self._in_class = prev_class
        self._expect("PUNC", "}")

    def _peek_has_modifier(self, modifier: str) -> bool:
        saved = self._save()
        try:
            while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
                if self._advance().value == modifier:
                    return True
            return False
        finally:
            self._restore(saved)

    def _parse_class_field(self) -> FieldDef | None:
        saved = self._save()
        try:
            while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
                self._advance()
            # PHP: public $x = 1;
            if self.language == "php" and self._peek().kind == "PHP_VAR":
                name = self._advance().value
                default = self._parse_expr() if self._match("OP", "=") else None
                self._consume_semicolon_or_newline()
                return FieldDef(name=name, default=default)
            # Kotlin: var x: Int = 0
            if self.language == "kotlin" and self._peek().value in ("var", "val"):
                self._advance()
                name = self._expect("IDENT").value
                ftype = self._parse_type() if self._match("OP", ":") else None
                default = self._parse_expr() if self._match("OP", "=") else None
                self._consume_semicolon_or_newline()
                return FieldDef(name=name, type_hint=ftype, default=default)
            # TS/JS: x: number = 0; or x = 0;
            if self.language in ("js", "ts") and self._peek().kind == "IDENT":
                name = self._advance().value
                ftype = self._parse_type() if self._match("OP", ":") else None
                default = self._parse_expr() if self._match("OP", "=") else None
                self._consume_semicolon_or_newline()
                return FieldDef(name=name, type_hint=ftype, default=default)
            # Java/C#/C++: Type name [= expr];
            ftype = self._try_parse_type()
            if ftype is not None and self._peek().kind == "IDENT":
                name = self._advance().value
                default = self._parse_expr() if self._match("OP", "=") else None
                self._consume_semicolon_or_newline()
                return FieldDef(name=name, type_hint=ftype, default=default)
            self._restore(saved)
            return None
        except ConversionError:
            self._restore(saved)
            return None

    # ------------------------------------------------------------------
    # Functions & Methods
    # ------------------------------------------------------------------

    def _looks_like_function(self) -> bool:
        saved = self._save()
        try:
            while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
                self._advance()
            tok = self._peek()
            if tok.kind != "IDENT":
                return False
            if tok.value in ("function", "func", "fn", "fun"):
                return True
            # JS/TS arrow function: const/let/var name = [async] (...) => ...
            if self.language in ("js", "ts") and tok.value in ("const", "let", "var"):
                self._advance()
                if self._peek().kind == "IDENT":
                    self._advance()
                    if self._match("OP", ":"):
                        self._try_parse_type()
                    if self._match("OP", "="):
                        self._match("IDENT", "async")
                        if self._peek().value == "(":
                            self._skip_balanced("(", ")")
                            if self._match("OP", ":"):
                                self._try_parse_type()
                            return self._peek().value == "=>"
                return False
            # Java/C#/C++ typed function: <Type> <name>(...) {
            if self.language in ("java", "csharp", "cpp"):
                if self._try_parse_type() is None:
                    return False
                if self._peek().kind != "IDENT":
                    return False
                self._advance()
                if self._peek().value != "(":
                    return False
                self._skip_balanced("(", ")")
                return self._peek().value == "{"
            return False
        finally:
            self._restore(saved)

    def _looks_like_class_method(self, class_name: str) -> bool:
        saved = self._save()
        try:
            while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
                self._advance()
            tok = self._peek()
            if tok.kind != "IDENT":
                return False
            if tok.value in ("function", "func", "fn", "fun", "constructor"):
                return True
            # Constructor Name(...) { or JS/TS method name(...) {
            if self._peek(1).value == "(":
                self._advance()
                self._skip_balanced("(", ")")
                if self._match("OP", ":"):
                    self._try_parse_type()
                # C++ initializer list: Point(int x) : x(x) {
                if self.language == "cpp" and self._peek().value == ":":
                    while self._peek().kind != "EOF" and self._peek().value != "{":
                        self._advance()
                return self._peek().value == "{"
            # Typed method: Type name(...) {
            if self.language in ("java", "csharp", "cpp"):
                if self._try_parse_type() is None:
                    return False
                if self._peek().kind != "IDENT":
                    return False
                self._advance()
                if self._peek().value != "(":
                    return False
                self._skip_balanced("(", ")")
                return self._peek().value == "{"
            return False
        finally:
            self._restore(saved)

    def _skip_balanced(self, open_ch: str, close_ch: str) -> None:
        if self._peek().value != open_ch:
            return
        depth = 0
        while self._peek().kind != "EOF":
            tok = self._advance()
            if tok.value == open_ch:
                depth += 1
            elif tok.value == close_ch:
                depth -= 1
                if depth == 0:
                    return

    def _parse_function(self, class_name: str | None = None) -> FuncDef:
        start_line = self._peek().line
        is_async = False
        while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
            if self._advance().value == "async":
                is_async = True

        tok = self._peek()

        # JS/TS arrow function: const name = [async] (params) => ...
        if self.language in ("js", "ts") and tok.value in ("const", "let", "var"):
            self._advance()
            name = self._expect("IDENT").value
            if self._match("OP", ":"):
                self._parse_type()
            self._expect("OP", "=")
            if self._match("IDENT", "async"):
                is_async = True
            params = self._parse_param_list()
            ret_type = self._parse_type() if self._match("OP", ":") else None
            self._expect("OP", "=>")
            if self._peek().value == "{":
                body = self._parse_block()
            else:
                expr = self._parse_expr()
                self._consume_semicolon_or_newline()
                body = [Return(value=expr, lineno=expr.lineno)]
            return FuncDef(name, params, ret_type, body, lineno=start_line, is_async=is_async)

        ret_type: IRType | None = None
        if tok.value in ("function", "func", "fn", "fun"):
            self._advance()
            name = self._expect("IDENT").value
        elif tok.value == "constructor" or (class_name and tok.value == class_name and self._peek(1).value == "("):
            name = self._advance().value
            ret_type = VOID_TYPE
        elif self.language in ("js", "ts") and self._peek(1).value == "(":
            name = self._advance().value
        else:
            ret_type = self._parse_type()
            name = self._expect("IDENT").value

        params = self._parse_param_list()

        # Return type after params: TS/Kotlin `: Type`, Rust `-> Type`, Go `Type`
        if self.language in ("ts", "kotlin", "php") and self._match("OP", ":"):
            ret_type = self._parse_type()
        elif self.language == "rust" and self._match("OP", "->"):
            ret_type = self._parse_type()
        elif self.language == "go" and self._peek().value != "{":
            ret_type = self._parse_type()

        # C++ constructor member initializer list: : x(x), y(y)
        init_stmts: list[Stmt] = []
        if self.language == "cpp" and class_name and name == class_name and self._match("OP", ":"):
            while self._peek().kind != "EOF" and self._peek().value != "{":
                f_name = self._expect("IDENT").value
                self._expect("PUNC", "(")
                val = self._parse_expr()
                self._expect("PUNC", ")")
                init_stmts.append(
                    Assign(
                        target=Attr(Var("self", lineno=start_line), f_name, lineno=start_line),
                        value=val,
                        lineno=start_line,
                    )
                )
                self._match("PUNC", ",")

        # Kotlin single-expression function `fun add(a: Int, b: Int): Int = a + b`
        if self.language == "kotlin" and self._match("OP", "="):
            expr = self._parse_expr()
            self._consume_semicolon_or_newline()
            body: list[Stmt] = [Return(value=expr, lineno=expr.lineno)]
        else:
            body = init_stmts + self._parse_block()

        # Rust implicit tail return: if last statement is ExprStmt or match Switch
        if (
            self.language == "rust"
            and ret_type is not None
            and ret_type != VOID_TYPE
            and body
        ):
            if isinstance(body[-1], ExprStmt) and not isinstance(body[-1].expr, MethodCall):
                body[-1] = Return(value=body[-1].expr, lineno=body[-1].lineno)
            elif isinstance(body[-1], Switch):
                sw = body[-1]
                for idx, (vals, arm_stmts) in enumerate(sw.cases):
                    if arm_stmts and isinstance(arm_stmts[-1], ExprStmt):
                        arm_stmts[-1] = Return(value=arm_stmts[-1].expr, lineno=arm_stmts[-1].lineno)
                if sw.default and isinstance(sw.default[-1], ExprStmt):
                    sw.default[-1] = Return(value=sw.default[-1].expr, lineno=sw.default[-1].lineno)

        return FuncDef(name, params, ret_type, body, lineno=start_line, is_async=is_async)

    def _parse_param_list(self) -> list[Param]:
        self._expect("PUNC", "(")
        params: list[Param] = []
        while self._peek().kind != "EOF" and self._peek().value != ")":
            # Rust `&self` / `&mut self` / `self`
            if self.language == "rust":
                saved = self._save()
                self._match("OP", "&")
                self._match("IDENT", "mut")
                if self._peek().value == "self":
                    self._advance()
                    self._match("PUNC", ",")
                    continue
                self._restore(saved)

            if self.language == "php":
                p_type: IRType | None = None
                if self._peek().kind == "IDENT":
                    p_type = self._parse_type()
                p_name = self._expect("PHP_VAR").value
                default = self._parse_expr() if self._match("OP", "=") else None
                params.append(Param(p_name, p_type, default))
            elif self.language == "go":
                # Go allows grouped params: `a, b int`
                names = [self._expect("IDENT").value]
                while self._peek().value == ",":
                    saved = self._save()
                    self._advance()
                    if self._peek().kind == "IDENT" and self._peek(1).value in (",", ")") or (
                        self._peek().kind == "IDENT" and self._peek(1).kind == "IDENT"
                    ):
                        # Check if next is another grouped param name before a shared type
                        if self._peek(1).value == ",":
                            names.append(self._advance().value)
                            continue
                        if self._peek(1).kind == "IDENT" or self._peek(1).value in ("[", "*"):
                            # Look ahead to see if there's a type after it
                            names.append(self._advance().value)
                            break
                    self._restore(saved)
                    break
                p_type = self._parse_type()
                for n in names:
                    params.append(Param(n, p_type))
            elif self.language in ("ts", "rust", "kotlin"):
                is_rest = bool(self._match("OP", "..."))
                self._match("IDENT", "mut")
                p_name = self._expect("IDENT").value
                p_type = self._parse_type() if self._match("OP", ":") else None
                default = self._parse_expr() if self._match("OP", "=") else None
                params.append(Param(p_name, p_type, default, is_rest=is_rest))
            elif self.language == "js":
                is_rest = bool(self._match("OP", "..."))
                p_name = self._expect("IDENT").value
                default = self._parse_expr() if self._match("OP", "=") else None
                params.append(Param(p_name, None, default, is_rest=is_rest))
            else:
                # Java, C#, C++: [modifiers] Type name [= default]
                while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
                    self._advance()
                p_type = self._parse_type()
                p_name = self._expect("IDENT").value
                # C-style array suffix: int arr[]
                if self._match("PUNC", "["):
                    self._expect("PUNC", "]")
                    p_type = ListType(p_type)
                default = self._parse_expr() if self._match("OP", "=") else None
                params.append(Param(p_name, p_type, default))

            if not self._match("PUNC", ","):
                break
        self._expect("PUNC", ")")
        return params

    # ------------------------------------------------------------------
    # Type parser
    # ------------------------------------------------------------------

    def _try_parse_type(self) -> IRType | None:
        saved = self._save()
        try:
            return self._parse_type()
        except ConversionError:
            self._restore(saved)
            return None

    def _parse_type(self) -> IRType:
        # C++/Rust qualifiers: const, &mut, &, *, unsigned, signed
        has_signedness = False
        while self._peek().value in ("const", "&", "*", "mut", "unsigned", "signed"):
            if self._advance().value in ("unsigned", "signed"):
                has_signedness = True

        # Go slice `[]T` or map `map[K]V`
        if self._match("PUNC", "["):
            self._expect("PUNC", "]")
            elem = self._parse_type()
            return ListType(elem)

        tok = self._peek()
        if tok.kind != "IDENT":
            if has_signedness:
                return INT_TYPE
            raise ConversionError(f"Expected type name at line {tok.line}, got {tok.value!r}.")

        name = self._advance().value
        # C++ multi-word primitive types: `long long`, `long double`, `long int`, `short int`
        if self.language == "cpp":
            while name in ("long", "short") and self._peek().kind == "IDENT" and self._peek().value in ("long", "int", "double"):
                nxt = self._advance().value
                name = "double" if nxt == "double" else "long"

        # Qualified name like std::string, std::vector, java.util.List
        while self._peek().value in ("::", "."):
            self._advance()
            name = self._expect("IDENT").value

        # Go map[K]V
        if name == "map" and self._match("PUNC", "["):
            k = self._parse_type()
            self._expect("PUNC", "]")
            v = self._parse_type()
            return MapType(k, v)

        # Generic args: List<int>, Vec<i64>, HashMap<String, i64>, Record<string, number>
        if self._match("OP", "<"):
            args = [self._parse_type()]
            while self._match("PUNC", ","):
                args.append(self._parse_type())
            self._expect_gt_for_generic()
            lower = name.lower()
            if lower in ("list", "arraylist", "mutablelist", "vector", "vec", "array", "slice", "set"):
                base: IRType = ListType(args[0])
            elif lower in ("map", "hashmap", "mutablemap", "unordered_map", "dictionary", "record") and len(args) >= 2:
                base = MapType(args[0], args[1])
            elif lower in ("option", "optional"):
                base = args[0]
            else:
                base = ClassType(name)
        else:
            if name in self.type_aliases:
                base = self.type_aliases[name]
            elif name in _PRIMITIVE_TYPE_NAMES:
                base = _PRIMITIVE_TYPE_NAMES[name]
            else:
                base = ClassType(name)

        # Trailing array brackets `int[]`, `number[]`, nullable `?`, C++ `&`/`*`
        while True:
            if self._peek().value == "[" and self._peek(1).value == "]":
                self._advance()
                self._advance()
                base = ListType(base)
            elif self._peek().value in ("?", "&", "*"):
                self._advance()
            else:
                break
        return base

    def _expect_gt_for_generic(self) -> None:
        tok = self._peek()
        if tok.kind == "OP" and tok.value == ">":
            self._advance()
            return
        if tok.kind == "OP" and tok.value == ">>":
            # Split `>>` into two `>` tokens for nested generics like List<List<int>>
            self.tokens[self.pos] = Token("OP", ">", tok.line)
            self.tokens.insert(self.pos + 1, Token("OP", ">", tok.line))
            self._advance()
            return
        raise ConversionError(f"Expected '>' closing generic type at line {tok.line}.")

    # ------------------------------------------------------------------
    # Blocks & Statements
    # ------------------------------------------------------------------

    def _parse_block(self) -> list[Stmt]:
        self._expect("PUNC", "{")
        stmts: list[Stmt] = []
        while self._peek().kind != "EOF" and self._peek().value != "}":
            if self._peek().kind == "PUNC" and self._peek().value == ";":
                self._advance()
                continue
            stmts.extend(self._parse_statement())
        self._expect("PUNC", "}")
        return stmts

    def _parse_body_or_single(self) -> list[Stmt]:
        if self._peek().value == "{":
            return self._parse_block()
        return self._parse_statement()

    def _parse_statement(self) -> list[Stmt]:
        tok = self._peek()

        if tok.kind == "IDENT":
            if tok.value == "if":
                return [self._parse_if()]
            if tok.value == "switch":
                return [self._parse_switch()]
            if tok.value == "match" and self.language == "rust":
                return [self._parse_rust_match(as_return=False)]
            if tok.value == "when" and self.language == "kotlin":
                return [self._parse_kotlin_when()]
            if tok.value == "do":
                return [self._parse_do_while()]
            if tok.value == "while":
                return [self._parse_while()]
            if tok.value == "loop" and self.language == "rust":
                self._advance()
                return [While(test=Literal(True, lineno=tok.line), body=self._parse_block(), lineno=tok.line)]
            if tok.value in ("for", "foreach"):
                return [self._parse_for()]
            if tok.value in ("function", "async") and self._looks_like_function():
                return [self._parse_function()]
            if tok.value == "return":
                return [self._parse_return()]
            if tok.value == "break":
                self._advance()
                self._consume_semicolon_or_newline()
                return [Break(lineno=tok.line)]
            if tok.value == "continue":
                self._advance()
                self._consume_semicolon_or_newline()
                return [Continue(lineno=tok.line)]
            if tok.value == "try":
                return [self._parse_try()]
            if tok.value == "throw":
                return [self._parse_throw()]
            if tok.value == "echo" and self.language == "php":
                return [self._parse_php_echo()]
            if tok.value == "println!" and self.language == "rust":
                return [self._parse_rust_println()]
            if tok.value == "std" and self._peek(1).value == "::" and self._peek(2).value == "cout":
                return self._parse_cpp_cout()
            if tok.value == "cout" and self._peek(1).value == "<<":
                return self._parse_cpp_cout()
            if tok.value == "std" and self._peek(1).value == "::" and self._peek(2).value == "cin":
                return [self._parse_cpp_cin()]
            if tok.value == "cin" and self._peek(1).value == ">>":
                return [self._parse_cpp_cin()]
            # Skip C++ fast-IO boilerplate: ios::sync_with_stdio(...); cin.tie(...);
            if self.language == "cpp" and (
                (tok.value in ("ios", "ios_base") and self._peek(1).value == "::")
                or (tok.value in ("cin", "cout") and self._peek(1).value == "." and self._peek(2).value == "tie")
            ):
                while not self._at_stmt_end():
                    self._advance(skip_nl=False)
                self._consume_semicolon_or_newline()
                return []

        # Variable declarations (single or comma-separated multi-decl)
        decls = self._try_parse_var_decl()
        if decls is not None:
            return decls

        # Prefix ++x / --x
        if tok.kind == "OP" and tok.value in ("++", "--"):
            op = "+" if tok.value == "++" else "-"
            self._advance()
            target = self._parse_postfix()
            self._consume_semicolon_or_newline()
            return [AugAssign(target=target, op=op, value=Literal(1, lineno=tok.line), lineno=tok.line)]

        # Expression or assignment / print call
        expr = self._parse_expr()

        # Postfix ++ / --
        if self._peek().kind == "OP" and self._peek().value in ("++", "--"):
            op = "+" if self._advance().value == "++" else "-"
            self._consume_semicolon_or_newline()
            return [AugAssign(target=expr, op=op, value=Literal(1, lineno=tok.line), lineno=tok.line)]

        # Go short var decl `x := expr`
        if self.language == "go" and self._match("OP", ":="):
            if not isinstance(expr, Var):
                raise ConversionError(f"Invalid short variable declaration at line {tok.line}.")
            val = self._parse_expr()
            self._consume_semicolon_or_newline()
            return [VarDecl(name=expr.name, value=val, lineno=tok.line)]

        # Assignment `=` (supports chained assignment `a = b = c = 0;`)
        if self._match("OP", "="):
            targets: list[Expr] = [expr]
            val = self._parse_expr()
            while self._match("OP", "="):
                targets.append(val)
                val = self._parse_expr()
            # Go `arr = append(arr, x)` -> `arr.push(x)`
            if (
                len(targets) == 1
                and self.language == "go"
                and isinstance(expr, Var)
                and isinstance(val, Call)
                and val.func == "append"
                and len(val.args) == 2
                and isinstance(val.args[0], Var)
                and val.args[0].name == expr.name
            ):
                self._consume_semicolon_or_newline()
                return [
                    ExprStmt(
                        expr=MethodCall(target=expr, method="push", args=[val.args[1]], lineno=tok.line),
                        lineno=tok.line,
                    )
                ]
            self._consume_semicolon_or_newline()
            if len(targets) == 1:
                return [Assign(target=targets[0], value=val, lineno=tok.line)]
            # Right-to-left chained assignment: `a = b = 0` -> `b = 0; a = b`
            stmts: list[Stmt] = [Assign(target=targets[-1], value=val, lineno=tok.line)]
            for idx in range(len(targets) - 2, -1, -1):
                stmts.append(Assign(target=targets[idx], value=targets[idx + 1], lineno=tok.line))
            return stmts

        # Augmented assignment `+=`, `-=`, `*=`, `/=`, `%=`
        if self._peek().kind == "OP" and self._peek().value in ("+=", "-=", "*=", "/=", "%=", "//="):
            op = self._advance().value[:-1]
            val = self._parse_expr()
            self._consume_semicolon_or_newline()
            return [AugAssign(target=expr, op=op, value=val, lineno=tok.line)]

        self._consume_semicolon_or_newline()

        # Print statements
        print_stmt = self._maybe_print_expr(expr, tok.line)
        if print_stmt is not None:
            return [print_stmt]

        # Java map.put(k, v) / list.set(i, v) & Rust map.insert(k, v) -> Index assignment
        if (
            isinstance(expr, MethodCall)
            and len(expr.args) == 2
            and (
                (self.language == "java" and expr.method in ("put", "set"))
                or (self.language == "rust" and expr.method == "insert")
            )
        ):
            return [
                Assign(
                    target=Index(target=expr.target, index=expr.args[0], lineno=tok.line),
                    value=expr.args[1],
                    lineno=tok.line,
                )
            ]

        return [ExprStmt(expr=expr, lineno=tok.line)]

    def _maybe_print_expr(self, expr: Expr, lineno: int) -> Print | None:
        if isinstance(expr, MethodCall):
            if (
                self.language in ("js", "ts")
                and isinstance(expr.target, Var)
                and expr.target.name == "console"
                and expr.method == "log"
            ):
                return Print(args=expr.args, lineno=lineno)
            if (
                self.language == "java"
                and isinstance(expr.target, Attr)
                and isinstance(expr.target.target, Var)
                and expr.target.target.name == "System"
                and expr.target.name == "out"
                and expr.method in ("println", "print")
            ):
                return Print(args=expr.args, lineno=lineno)
            if (
                self.language == "csharp"
                and isinstance(expr.target, Var)
                and expr.target.name == "Console"
                and expr.method in ("WriteLine", "Write")
            ):
                return Print(args=expr.args, lineno=lineno)
            if (
                self.language == "go"
                and isinstance(expr.target, Var)
                and expr.target.name == "fmt"
                and expr.method in ("Println", "Print")
            ):
                return Print(args=expr.args, lineno=lineno)
        if isinstance(expr, Call):
            if self.language == "kotlin" and expr.func in ("println", "print"):
                return Print(args=expr.args, lineno=lineno)
            if self.language == "php" and expr.func == "array_push" and len(expr.args) == 2:
                return None
        return None

    def _parse_php_echo(self) -> Print:
        tok = self._advance()  # echo
        args = [self._parse_expr()]
        while self._match("PUNC", ","):
            args.append(self._parse_expr())
        self._consume_semicolon_or_newline()
        return Print(args=args, lineno=tok.line)

    def _parse_rust_println(self) -> Print:
        tok = self._advance()  # println!
        self._expect("PUNC", "(")
        args: list[Expr] = []
        if self._peek().value != ")":
            args.append(self._parse_expr())
            while self._match("PUNC", ","):
                if self._peek().value == ")":
                    break
                args.append(self._parse_expr())
        self._expect("PUNC", ")")
        self._consume_semicolon_or_newline()

        if not args:
            return Print(args=[], lineno=tok.line)
        if len(args) == 1:
            return Print(args=args, lineno=tok.line)
        first = args[0]
        if isinstance(first, Literal) and isinstance(first.value, str):
            fmt = first.value
            rest = args[1:]
            placeholders = fmt.count("{}")
            if fmt.strip() == " ".join(["{}"] * len(rest)) and placeholders == len(rest):
                return Print(args=rest, lineno=tok.line)
            if placeholders == len(rest):
                # Convert format string into InterpolatedString
                segments = fmt.split("{}")
                parts: list[Expr] = []
                for idx, seg in enumerate(segments):
                    if seg:
                        parts.append(Literal(seg, lineno=tok.line))
                    if idx < len(rest):
                        parts.append(rest[idx])
                return Print(args=[InterpolatedString(parts=parts, lineno=tok.line)], lineno=tok.line)
        raise ConversionError(
            f'Rust print formatting at line {tok.line} is outside the portable subset; use println!("{{}}", value).'
        )

    def _parse_cpp_cin(self) -> ReadInput:
        tok = self._peek()
        if self._match("IDENT", "std"):
            self._expect("OP", "::")
        self._expect("IDENT", "cin")
        targets: list[Expr] = []
        while self._match("OP", ">>"):
            targets.append(self._parse_postfix())
        self._consume_semicolon_or_newline()
        return ReadInput(targets=targets, lineno=tok.line)

    def _parse_cpp_cout(self) -> list[Stmt]:
        tok = self._peek()
        if self._match("IDENT", "std"):
            self._expect("OP", "::")
        self._expect("IDENT", "cout")
        lines_parts: list[list[Expr]] = [[]]
        while self._match("OP", "<<"):
            saved = self._save()
            if self._peek().value == "std" and self._peek(1).value == "::" and self._peek(2).value == "endl":
                self._advance()
                self._advance()
                self._advance()
                lines_parts.append([])
                continue
            if self._peek().kind == "IDENT" and self._peek().value == "endl":
                self._advance()
                lines_parts.append([])
                continue
            self._restore(saved)
            expr = self._parse_expr(stop_at_shift=True)
            if isinstance(expr, Literal) and isinstance(expr.value, str) and "\n" in expr.value:
                segs = expr.value.split("\n")
                for i, seg in enumerate(segs):
                    if seg:
                        lines_parts[-1].append(Literal(seg, lineno=tok.line))
                    if i < len(segs) - 1:
                        lines_parts.append([])
                continue
            lines_parts[-1].append(expr)
        self._consume_semicolon_or_newline()

        prints: list[Stmt] = []
        for parts in lines_parts:
            if not parts:
                continue
            # If parts are space-separated items like `a << " " << b`, use Print(args)
            if len(parts) == 1:
                prints.append(Print(args=parts, lineno=tok.line))
            elif all(
                not (isinstance(p, Literal) and isinstance(p.value, str) and p.value.endswith(" ") and p.value != " ")
                for p in parts
            ) and any(isinstance(p, Literal) and p.value == " " for p in parts):
                filtered = [p for p in parts if not (isinstance(p, Literal) and p.value == " ")]
                prints.append(Print(args=filtered, lineno=tok.line))
            else:
                prints.append(Print(args=[InterpolatedString(parts=parts, lineno=tok.line)], lineno=tok.line))
        return prints or [Print(args=[], lineno=tok.line)]

    def _try_parse_var_decl(self) -> list[Stmt] | None:
        saved = self._save()
        tok = self._peek()
        try:
            # Keyword declarations: let / const / var / val
            if tok.kind == "IDENT" and tok.value in ("let", "const", "var", "val"):
                kw = self._advance().value
                is_const = kw in ("const", "val")
                if self.language == "rust":
                    if self._match("IDENT", "mut"):
                        is_const = False
                    else:
                        is_const = True

                # JS/TS object destructuring: const { a, b: c = 1 } = expr;
                if self.language in ("js", "ts") and self._peek().value == "{":
                    self._advance()
                    bindings: list[tuple[str, str, Expr | None]] = []
                    while self._peek().kind != "EOF" and self._peek().value != "}":
                        src_key = self._expect("IDENT").value
                        local_name = src_key
                        if self._match("OP", ":"):
                            local_name = self._expect("IDENT").value
                        default_val = self._parse_expr() if self._match("OP", "=") else None
                        bindings.append((src_key, local_name, default_val))
                        if not self._match("PUNC", ","):
                            break
                    self._expect("PUNC", "}")
                    self._expect("OP", "=")
                    val = self._parse_expr()
                    self._consume_semicolon_or_newline()
                    return [
                        DestructureObj(
                            bindings=bindings, value=val, is_const=is_const, lineno=tok.line
                        )
                    ]

                # JS/TS array destructuring: const [a, b] = expr;
                if self.language in ("js", "ts") and self._peek().value == "[":
                    self._advance()
                    names: list[str] = []
                    while self._peek().kind != "EOF" and self._peek().value != "]":
                        names.append(self._expect("IDENT").value)
                        if not self._match("PUNC", ","):
                            break
                    self._expect("PUNC", "]")
                    self._expect("OP", "=")
                    val = self._parse_expr()
                    self._consume_semicolon_or_newline()
                    return [
                        DestructureList(
                            names=names, value=val, is_const=is_const, lineno=tok.line
                        )
                    ]

                # C++ `const int x = 1, y = 2;`
                if self.language == "cpp" and kw == "const":
                    t = self._parse_type()
                    decls: list[Stmt] = []
                    while True:
                        name = self._expect("IDENT").value
                        val = self._parse_expr() if self._match("OP", "=") else None
                        decls.append(VarDecl(name=name, value=val, type_hint=t, is_const=True, lineno=tok.line))
                        if not self._match("PUNC", ","):
                            break
                    self._consume_semicolon_or_newline()
                    return decls

                decls = []
                while True:
                    name = self._expect("IDENT").value
                    type_hint: IRType | None = None
                    if self._match("OP", ":"):
                        type_hint = self._parse_type()
                    elif self.language == "go" and self._peek().value not in ("=", ",") and not self._at_stmt_end():
                        type_hint = self._parse_type()
                    val = self._parse_expr() if self._match("OP", "=") else None
                    decls.append(
                        VarDecl(
                            name=name,
                            value=val,
                            type_hint=type_hint,
                            is_const=is_const,
                            lineno=tok.line,
                        )
                    )
                    if not self._match("PUNC", ","):
                        break
                self._consume_semicolon_or_newline()
                return decls

            # Typed declarations in Java, C#, C++: [modifiers] Type name [= expr], name2 [= expr];
            if self.language in ("java", "csharp", "cpp"):
                is_const = False
                while self._peek().kind == "IDENT" and self._peek().value in _MODIFIERS:
                    if self._advance().value in ("const", "final", "readonly"):
                        is_const = True
                t = self._try_parse_type()
                if t is not None and self._peek().kind == "IDENT":
                    name = self._advance().value
                    if self._peek().value in ("=", ";", ","):
                        hint = None if t == UNKNOWN_TYPE else t
                        val = self._parse_expr() if self._match("OP", "=") else None
                        decls = [
                            VarDecl(
                                name=name,
                                value=val,
                                type_hint=hint,
                                is_const=is_const,
                                lineno=tok.line,
                            )
                        ]
                        while self._match("PUNC", ","):
                            extra_name = self._expect("IDENT").value
                            extra_val = self._parse_expr() if self._match("OP", "=") else None
                            decls.append(
                                VarDecl(
                                    name=extra_name,
                                    value=extra_val,
                                    type_hint=hint,
                                    is_const=is_const,
                                    lineno=tok.line,
                                )
                            )
                        self._consume_semicolon_or_newline()
                        return decls
            self._restore(saved)
            return None
        except ConversionError:
            self._restore(saved)
            return None

    def _parse_if(self) -> If:
        tok = self._expect("IDENT", "if")
        test = self._parse_condition()
        body = self._parse_body_or_single()
        elifs: list[tuple[Expr, list[Stmt]]] = []
        orelse: list[Stmt] = []
        while self._match("IDENT", "else") or (
            self.language == "php" and self._peek().value == "elseif"
        ):
            if self._peek().value == "elseif":
                self._advance()
                e_test = self._parse_condition()
                e_body = self._parse_body_or_single()
                elifs.append((e_test, e_body))
            elif self._match("IDENT", "if"):
                e_test = self._parse_condition()
                e_body = self._parse_body_or_single()
                elifs.append((e_test, e_body))
            else:
                orelse = self._parse_body_or_single()
                break
        return If(test=test, body=body, elifs=elifs, orelse=orelse, lineno=tok.line)

    def _parse_while(self) -> While:
        tok = self._expect("IDENT", "while")
        test = self._parse_condition()
        body = self._parse_body_or_single()
        return While(test=test, body=body, lineno=tok.line)

    def _parse_do_while(self) -> DoWhile:
        tok = self._expect("IDENT", "do")
        body = self._parse_block()
        self._expect("IDENT", "while")
        test = self._parse_condition()
        self._consume_semicolon_or_newline()
        return DoWhile(body=body, test=test, lineno=tok.line)

    def _parse_switch(self) -> Switch:
        tok = self._expect("IDENT", "switch")
        subject = self._parse_condition()
        self._expect("PUNC", "{")
        cases: list[tuple[list[Expr], list[Stmt]]] = []
        default: list[Stmt] = []
        pending_vals: list[Expr] = []
        while self._peek().kind != "EOF" and self._peek().value != "}":
            if self._match("IDENT", "case"):
                val = self._parse_expr()
                pending_vals.append(val)
                # Go multi-value case: `case 1, 2:`
                while self._match("PUNC", ","):
                    pending_vals.append(self._parse_expr())
                self._expect("OP", ":")
                # Fallthrough grouping: `case 404: case 410: ...`
                if self._peek().value == "case":
                    continue
                body: list[Stmt] = []
                while self._peek().kind != "EOF" and self._peek().value not in ("case", "default", "}"):
                    stmts = self._parse_statement()
                    for s in stmts:
                        if isinstance(s, Break):
                            continue
                        body.append(s)
                cases.append((pending_vals, body))
                pending_vals = []
            elif self._match("IDENT", "default"):
                self._expect("OP", ":")
                while self._peek().kind != "EOF" and self._peek().value not in ("case", "default", "}"):
                    stmts = self._parse_statement()
                    for s in stmts:
                        if isinstance(s, Break):
                            continue
                        default.append(s)
            else:
                self._advance()
        self._expect("PUNC", "}")
        return Switch(subject=subject, cases=cases, default=default, lineno=tok.line)

    def _parse_rust_match(self, as_return: bool = False) -> Switch:
        tok = self._expect("IDENT", "match")
        subject = self._parse_expr(stop_at_brace=True)
        self._expect("PUNC", "{")
        cases: list[tuple[list[Expr], list[Stmt]]] = []
        default: list[Stmt] = []
        while self._peek().kind != "EOF" and self._peek().value != "}":
            if self._peek().kind == "IDENT" and self._peek().value == "_":
                self._advance()
                self._expect("OP", "=>")
                arm_body = self._parse_arm_body(as_return=as_return)
                default = arm_body
            else:
                vals = [self._parse_bitxor()]
                while self._match("OP", "|"):
                    vals.append(self._parse_bitxor())
                self._expect("OP", "=>")
                arm_body = self._parse_arm_body(as_return=as_return)
                cases.append((vals, arm_body))
            self._match("PUNC", ",")
        self._expect("PUNC", "}")
        self._match("PUNC", ";")
        return Switch(subject=subject, cases=cases, default=default, lineno=tok.line)

    def _parse_kotlin_when(self) -> Switch:
        tok = self._expect("IDENT", "when")
        subject = self._parse_condition()
        self._expect("PUNC", "{")
        cases: list[tuple[list[Expr], list[Stmt]]] = []
        default: list[Stmt] = []
        while self._peek().kind != "EOF" and self._peek().value != "}":
            if self._match("IDENT", "else"):
                self._expect("OP", "->")
                default = self._parse_arm_body(as_return=False)
            else:
                vals = [self._parse_expr()]
                while self._match("PUNC", ","):
                    vals.append(self._parse_expr())
                self._expect("OP", "->")
                cases.append((vals, self._parse_arm_body(as_return=False)))
            self._consume_semicolon_or_newline()
        self._expect("PUNC", "}")
        return Switch(subject=subject, cases=cases, default=default, lineno=tok.line)

    def _parse_arm_body(self, as_return: bool) -> list[Stmt]:
        if self._peek().value == "{":
            return self._parse_block()
        if self._peek().kind == "IDENT" and self._peek().value in ("return", "break", "continue", "throw", "if", "for", "while"):
            return self._parse_statement()
        expr = self._parse_expr()
        if as_return:
            return [Return(value=expr, lineno=expr.lineno)]
        return [ExprStmt(expr=expr, lineno=expr.lineno)]

    def _parse_condition(self) -> Expr:
        if self._peek().value == "(":
            # In Go/Rust, `(a && b) || c` starts with `(` too; check if matching `)` is followed by `{` or stmt
            saved = self._save()
            self._advance()
            expr = self._parse_expr()
            if self._match("PUNC", ")") and (
                self.language not in ("go", "rust") or self._peek().value == "{"
            ):
                return expr
            self._restore(saved)
        return self._parse_expr(stop_at_brace=True)

    def _parse_for(self) -> Stmt:
        tok = self._advance()  # for / foreach

        # Go `for { ... }`, `for cond { ... }`, `for _, x := range arr { ... }`, `for i := 0; i < n; i++ { ... }`
        if self.language == "go":
            return self._parse_go_for(tok.line)

        # Rust `for x in iter { ... }` or `for i in 0..n { ... }`
        if self.language == "rust":
            var = self._expect("IDENT").value
            self._expect("IDENT", "in")
            return self._parse_range_or_each_iter(var, tok.line)

        # Kotlin `for (x in iter)` or `for (i in 0 until n)` or `for (i in 0..n)`
        if self.language == "kotlin":
            self._expect("PUNC", "(")
            var = self._expect("IDENT").value
            self._expect("IDENT", "in")
            stmt = self._parse_kotlin_for_iter(var, tok.line)
            return stmt

        # PHP `foreach ($arr as $x)`
        if tok.value == "foreach" and self.language == "php":
            self._expect("PUNC", "(")
            iterable = self._parse_expr()
            self._expect("IDENT", "as")
            var = self._expect("PHP_VAR").value
            self._expect("PUNC", ")")
            body = self._parse_body_or_single()
            return ForEach(var=var, iterable=iterable, body=body, lineno=tok.line)

        # C# `foreach (var x in arr)`
        if tok.value == "foreach" and self.language == "csharp":
            self._expect("PUNC", "(")
            self._parse_type()
            var = self._expect("IDENT").value
            self._expect("IDENT", "in")
            iterable = self._parse_expr()
            self._expect("PUNC", ")")
            body = self._parse_body_or_single()
            return ForEach(var=var, iterable=iterable, body=body, lineno=tok.line)

        self._expect("PUNC", "(")

        # Try JS/TS `for (let/const/var x of arr)` and `for (let/const/var k in obj)`
        if self.language in ("js", "ts"):
            saved = self._save()
            self._match("IDENT", "let") or self._match("IDENT", "const") or self._match("IDENT", "var")
            if self._peek().kind == "IDENT" and self._peek(1).value in ("of", "in"):
                var = self._advance().value
                kind_kw = self._advance().value
                iterable = self._parse_expr()
                self._expect("PUNC", ")")
                body = self._parse_body_or_single()
                return ForEach(var=var, iterable=iterable, body=body, is_keys=(kind_kw == "in"), lineno=tok.line)
            self._restore(saved)

        # Try Java/C++ range-for `for (Type x : arr)`
        if self.language in ("java", "cpp"):
            saved = self._save()
            try:
                self._parse_type()
                if self._peek().kind == "IDENT" and self._peek(1).value == ":":
                    var = self._advance().value
                    self._advance()  # :
                    iterable = self._parse_expr()
                    self._expect("PUNC", ")")
                    body = self._parse_body_or_single()
                    return ForEach(var=var, iterable=iterable, body=body, lineno=tok.line)
            except ConversionError:
                pass
            self._restore(saved)

        # Standard C-style `for (init; cond; update)`
        init: Stmt | None = None
        if not self._match("PUNC", ";"):
            init = self._parse_for_header_stmt()
            self._match("PUNC", ";")
        cond: Expr | None = None
        if not self._match("PUNC", ";"):
            cond = self._parse_expr()
            self._expect("PUNC", ";")
        update: Stmt | None = None
        if self._peek().value != ")":
            update = self._parse_for_header_stmt()
        self._expect("PUNC", ")")
        body = self._parse_body_or_single()
        return self._simplify_c_for(init, cond, update, body, tok.line)

    def _parse_go_for(self, lineno: int) -> Stmt:
        # `for { ... }` -> while True
        if self._peek().value == "{":
            return While(test=Literal(True, lineno=lineno), body=self._parse_block(), lineno=lineno)

        # `for _, x := range arr { ... }` or `for x := range arr { ... }`
        saved = self._save()
        if self._peek().kind == "IDENT":
            first = self._advance().value
            second: str | None = None
            if self._match("PUNC", ","):
                second = self._expect("IDENT").value
            if self._match("OP", ":=") or self._match("OP", "="):
                if self._match("IDENT", "range"):
                    iterable = self._parse_expr(stop_at_brace=True)
                    body = self._parse_block()
                    var = second if second and second != "_" else first
                    return ForEach(var=var, iterable=iterable, body=body, lineno=lineno)
        self._restore(saved)

        # Check if C-style `for init; cond; update { ... }`
        saved = self._save()
        has_semi = False
        depth = 0
        while self._peek().kind != "EOF":
            t = self._advance()
            if t.value in ("(", "["):
                depth += 1
            elif t.value in (")", "]"):
                depth -= 1
            elif t.value == ";" and depth == 0:
                has_semi = True
                break
            elif t.value == "{" and depth == 0:
                break
        self._restore(saved)

        if not has_semi:
            cond = self._parse_expr(stop_at_brace=True)
            return While(test=cond, body=self._parse_block(), lineno=lineno)

        init: Stmt | None = None
        if not self._match("PUNC", ";"):
            init = self._parse_for_header_stmt()
            self._match("PUNC", ";")
        cond_expr: Expr | None = None
        if not self._match("PUNC", ";"):
            cond_expr = self._parse_expr()
            self._expect("PUNC", ";")
        update: Stmt | None = None
        if self._peek().value != "{":
            update = self._parse_for_header_stmt()
        body = self._parse_block()
        return self._simplify_c_for(init, cond_expr, update, body, lineno)

    def _parse_range_or_each_iter(self, var: str, lineno: int) -> Stmt:
        start_or_iter = self._parse_expr(stop_at_brace=True, stop_at_range=True)
        if self._peek().kind == "OP" and self._peek().value in ("..", "..="):
            inclusive = self._advance().value == "..="
            stop = self._parse_expr(stop_at_brace=True)
            body = self._parse_block()
            return ForRange(
                var=var,
                start=start_or_iter,
                stop=stop,
                step=None,
                inclusive=inclusive,
                body=body,
                lineno=lineno,
            )
        body = self._parse_block()
        return ForEach(var=var, iterable=start_or_iter, body=body, lineno=lineno)

    def _parse_kotlin_for_iter(self, var: str, lineno: int) -> Stmt:
        start_or_iter = self._parse_expr(stop_at_range=True)
        if self._match("OP", ".."):
            stop = self._parse_expr()
            step: Expr | None = self._parse_expr() if self._match("IDENT", "step") else None
            self._expect("PUNC", ")")
            body = self._parse_body_or_single()
            return ForRange(var=var, start=start_or_iter, stop=stop, step=step, inclusive=True, body=body, lineno=lineno)
        if self._match("IDENT", "until"):
            stop = self._parse_expr()
            step = self._parse_expr() if self._match("IDENT", "step") else None
            self._expect("PUNC", ")")
            body = self._parse_body_or_single()
            return ForRange(var=var, start=start_or_iter, stop=stop, step=step, inclusive=False, body=body, lineno=lineno)
        if self._match("IDENT", "downTo"):
            stop = self._parse_expr()
            step_val: Expr = self._parse_expr() if self._match("IDENT", "step") else Literal(1, lineno=lineno)
            step = UnaryOp("-", step_val, lineno=lineno)
            self._expect("PUNC", ")")
            body = self._parse_body_or_single()
            return ForRange(var=var, start=start_or_iter, stop=stop, step=step, inclusive=True, body=body, lineno=lineno)
        self._expect("PUNC", ")")
        body = self._parse_body_or_single()
        return ForEach(var=var, iterable=start_or_iter, body=body, lineno=lineno)

    def _parse_for_header_stmt(self) -> Stmt:
        tok = self._peek()
        # Try variable declaration without trailing semicolon requirement
        decl = self._try_parse_var_decl_inline()
        if decl is not None:
            return decl
        if tok.kind == "OP" and tok.value in ("++", "--"):
            op = "+" if self._advance().value == "++" else "-"
            target = self._parse_postfix()
            return AugAssign(target=target, op=op, value=Literal(1, lineno=tok.line), lineno=tok.line)
        expr = self._parse_expr(stop_at_brace=True)
        if self._peek().kind == "OP" and self._peek().value in ("++", "--"):
            op = "+" if self._advance().value == "++" else "-"
            return AugAssign(target=expr, op=op, value=Literal(1, lineno=tok.line), lineno=tok.line)
        if self.language == "go" and self._match("OP", ":="):
            if not isinstance(expr, Var):
                raise ConversionError(f"Invalid for-init at line {tok.line}.")
            return VarDecl(name=expr.name, value=self._parse_expr(stop_at_brace=True), lineno=tok.line)
        if self._match("OP", "="):
            return Assign(target=expr, value=self._parse_expr(stop_at_brace=True), lineno=tok.line)
        if self._peek().kind == "OP" and self._peek().value in ("+=", "-=", "*=", "/=", "%="):
            op = self._advance().value[:-1]
            return AugAssign(target=expr, op=op, value=self._parse_expr(stop_at_brace=True), lineno=tok.line)
        return ExprStmt(expr=expr, lineno=tok.line)

    def _try_parse_var_decl_inline(self) -> VarDecl | None:
        saved = self._save()
        tok = self._peek()
        try:
            if tok.kind == "IDENT" and tok.value in ("let", "var", "const"):
                self._advance()
                name = self._expect("IDENT").value
                t = self._parse_type() if self._match("OP", ":") else None
                self._expect("OP", "=")
                val = self._parse_expr(stop_at_brace=True)
                return VarDecl(name=name, value=val, type_hint=t, lineno=tok.line)
            if self.language in ("java", "csharp", "cpp"):
                t = self._try_parse_type()
                if t is not None and self._peek().kind == "IDENT":
                    name = self._advance().value
                    if self._match("OP", "="):
                        val = self._parse_expr(stop_at_brace=True)
                        return VarDecl(
                            name=name,
                            value=val,
                            type_hint=None if t == UNKNOWN_TYPE else t,
                            lineno=tok.line,
                        )
            self._restore(saved)
            return None
        except ConversionError:
            self._restore(saved)
            return None

    @staticmethod
    def _simplify_c_for(
        init: Stmt | None,
        cond: Expr | None,
        update: Stmt | None,
        body: list[Stmt],
        lineno: int,
    ) -> Stmt:
        """Convert simple counting C-style for loops into clean ForRange."""
        var_name: str | None = None
        start: Expr | None = None
        if isinstance(init, VarDecl) and init.value is not None:
            var_name = init.name
            start = init.value
        elif isinstance(init, Assign) and isinstance(init.target, Var):
            var_name = init.target.name
            start = init.value

        if (
            var_name
            and start is not None
            and isinstance(cond, Compare)
            and isinstance(cond.left, Var)
            and cond.left.name == var_name
            and cond.op in ("<", "<=", ">", ">=")
            and isinstance(update, AugAssign)
            and isinstance(update.target, Var)
            and update.target.name == var_name
            and update.op in ("+", "-")
        ):
            ascending = cond.op in ("<", "<=") and update.op == "+"
            descending = cond.op in (">", ">=") and update.op == "-"
            if ascending or descending:
                inclusive = cond.op in ("<=", ">=")
                if ascending and isinstance(update.value, Literal) and update.value.value == 1:
                    step: Expr | None = None
                elif ascending:
                    step = update.value
                else:
                    step = UnaryOp("-", update.value, lineno=lineno)
                return ForRange(
                    var=var_name,
                    start=start,
                    stop=cond.right,
                    step=step,
                    inclusive=inclusive,
                    body=body,
                    lineno=lineno,
                )
        return ForCStyle(init=init, cond=cond, update=update, body=body, lineno=lineno)

    def _parse_return(self) -> Return:
        tok = self._expect("IDENT", "return")
        if self._at_stmt_end():
            self._consume_semicolon_or_newline()
            return Return(value=None, lineno=tok.line)
        val = self._parse_expr()
        self._consume_semicolon_or_newline()
        return Return(value=val, lineno=tok.line)

    def _parse_try(self) -> TryCatch:
        tok = self._expect("IDENT", "try")
        try_body = self._parse_block()
        err_var: str | None = None
        catch_body: list[Stmt] = []
        finally_body: list[Stmt] = []
        if self._match("IDENT", "catch"):
            if self._match("PUNC", "("):
                # catch (e) / catch (Exception e) / catch (Exception $e) / catch (const std::exception& e)
                if self.language == "php":
                    if self._peek().kind == "IDENT":
                        self._parse_type()
                    err_var = self._expect("PHP_VAR").value
                else:
                    first = self._peek()
                    if self._peek(1).value == ")":
                        err_var = self._advance().value
                    else:
                        self._parse_type()
                        if self._peek().kind == "IDENT":
                            err_var = self._advance().value
                        elif first.kind == "IDENT":
                            err_var = first.value
                self._expect("PUNC", ")")
            catch_body = self._parse_block()
        if self._match("IDENT", "finally"):
            finally_body = self._parse_block()
        return TryCatch(
            try_body=try_body,
            err_var=err_var,
            catch_body=catch_body,
            finally_body=finally_body,
            lineno=tok.line,
        )

    def _parse_throw(self) -> Throw:
        tok = self._expect("IDENT", "throw")
        if self._match("IDENT", "new"):
            self._parse_type()
            self._expect("PUNC", "(")
            msg = self._parse_expr() if self._peek().value != ")" else Literal("error", lineno=tok.line)
            self._expect("PUNC", ")")
        else:
            msg = self._parse_expr()
        self._consume_semicolon_or_newline()
        return Throw(message=msg, lineno=tok.line)

    # ------------------------------------------------------------------
    # Expressions (Precedence Climbing)
    # ------------------------------------------------------------------

    def _parse_expr(
        self,
        stop_at_brace: bool = False,
        stop_at_range: bool = False,
        stop_at_shift: bool = False,
    ) -> Expr:
        return self._parse_ternary(
            stop_at_brace=stop_at_brace,
            stop_at_range=stop_at_range,
            stop_at_shift=stop_at_shift,
        )

    def _parse_ternary(
        self,
        stop_at_brace: bool = False,
        stop_at_range: bool = False,
        stop_at_shift: bool = False,
    ) -> Expr:
        expr = self._parse_nullish(
            stop_at_brace=stop_at_brace,
            stop_at_range=stop_at_range,
            stop_at_shift=stop_at_shift,
        )
        if self._match("OP", "?"):
            if_true = self._parse_expr()
            self._expect("OP", ":")
            if_false = self._parse_ternary(
                stop_at_brace=stop_at_brace,
                stop_at_range=stop_at_range,
                stop_at_shift=stop_at_shift,
            )
            return Ternary(test=expr, if_true=if_true, if_false=if_false, lineno=expr.lineno)
        return expr

    def _parse_nullish(self, **kw: bool) -> Expr:
        left = self._parse_or(**kw)
        while self._match("OP", "??"):
            right = self._parse_or(**kw)
            left = NullishCoalesce(left=left, right=right, lineno=left.lineno)
        return left

    def _parse_or(self, **kw: bool) -> Expr:
        left = self._parse_and(**kw)
        values = [left]
        while self._match("OP", "||") or (self.language == "php" and self._match("IDENT", "or")):
            values.append(self._parse_and(**kw))
        return left if len(values) == 1 else BoolOp("or", values, lineno=left.lineno)

    def _parse_and(self, **kw: bool) -> Expr:
        left = self._parse_bitor(**kw)
        values = [left]
        while self._match("OP", "&&") or (self.language == "php" and self._match("IDENT", "and")):
            values.append(self._parse_bitor(**kw))
        return left if len(values) == 1 else BoolOp("and", values, lineno=left.lineno)

    def _parse_bitor(self, **kw: bool) -> Expr:
        left = self._parse_bitxor(**kw)
        while self._match("OP", "|"):
            left = BinOp(left, "|", self._parse_bitxor(**kw), lineno=left.lineno)
        return left

    def _parse_bitxor(self, **kw: bool) -> Expr:
        left = self._parse_bitand(**kw)
        while self._match("OP", "^"):
            left = BinOp(left, "^", self._parse_bitand(**kw), lineno=left.lineno)
        return left

    def _parse_bitand(self, **kw: bool) -> Expr:
        left = self._parse_equality(**kw)
        while self._match("OP", "&"):
            left = BinOp(left, "&", self._parse_equality(**kw), lineno=left.lineno)
        return left

    def _parse_equality(self, **kw: bool) -> Expr:
        left = self._parse_relational(**kw)
        while self._peek().kind == "OP" and self._peek().value in ("===", "!==", "==", "!="):
            tok = self._advance()
            if self.language in ("js", "ts") and tok.value in ("==", "!="):
                raise ConversionError(
                    "Use strict equality (=== or !==) in JavaScript/TypeScript source."
                )
            op = "==" if tok.value in ("===", "==") else "!="
            right = self._parse_relational(**kw)
            left = Compare(left, op, right, lineno=tok.line)
        return left

    def _parse_relational(self, **kw: bool) -> Expr:
        left = self._parse_shift(**kw)
        while True:
            tok = self._peek()
            if tok.kind == "OP" and tok.value in ("<", "<=", ">", ">="):
                self._advance()
                right = self._parse_shift(**kw)
                left = Compare(left, tok.value, right, lineno=tok.line)
            elif tok.kind == "IDENT" and tok.value == "instanceof":
                self._advance()
                cls_name = self._expect("IDENT").value
                left = InstanceOf(operand=left, class_name=cls_name, lineno=tok.line)
            else:
                break
        return left

    def _parse_shift(self, **kw: bool) -> Expr:
        left = self._parse_additive(**kw)
        while self._peek().kind == "OP" and self._peek().value in ("<<", ">>"):
            if kw.get("stop_at_shift") and self._peek().value == "<<":
                break
            tok = self._advance()
            right = self._parse_additive(**kw)
            left = BinOp(left, tok.value, right, lineno=tok.line)
        return left

    def _parse_additive(self, **kw: bool) -> Expr:
        left = self._parse_multiplicative(**kw)
        while True:
            tok = self._peek()
            if tok.kind == "OP" and tok.value in ("+", "-"):
                self._advance()
                right = self._parse_multiplicative(**kw)
                left = BinOp(left, tok.value, right, lineno=tok.line)
            elif self.language == "php" and tok.kind == "OP" and tok.value == ".":
                self._advance()
                right = self._parse_multiplicative(**kw)
                left = BinOp(left, "+", right, lineno=tok.line)
            else:
                break
        return left

    def _parse_multiplicative(self, **kw: bool) -> Expr:
        left = self._parse_power(**kw)
        while self._peek().kind == "OP" and self._peek().value in ("*", "/", "%", "//"):
            tok = self._advance()
            right = self._parse_power(**kw)
            left = BinOp(left, tok.value, right, lineno=tok.line)
        return left

    def _parse_power(self, **kw: bool) -> Expr:
        left = self._parse_unary(**kw)
        if self._match("OP", "**"):
            right = self._parse_power(**kw)
            return BinOp(left, "**", right, lineno=left.lineno)
        return left

    def _parse_unary(self, **kw: bool) -> Expr:
        tok = self._peek()
        if tok.kind == "IDENT" and tok.value == "await":
            self._advance()
            return Await(expr=self._parse_unary(**kw), lineno=tok.line)
        if tok.kind == "IDENT" and tok.value == "typeof":
            self._advance()
            return TypeOf(operand=self._parse_unary(**kw), lineno=tok.line)
        if tok.kind == "OP" and tok.value == "!":
            self._advance()
            return UnaryOp("not", self._parse_unary(**kw), lineno=tok.line)
        if tok.kind == "OP" and tok.value in ("-", "+", "~"):
            self._advance()
            return UnaryOp(tok.value, self._parse_unary(**kw), lineno=tok.line)
        if tok.kind == "OP" and tok.value == "...":
            self._advance()
            return Spread(expr=self._parse_unary(**kw), lineno=tok.line)
        # Rust / Go / C++ address-of `&x` / `&mut x` / deref `*x`
        if self.language in ("rust", "go", "cpp") and tok.kind == "OP" and tok.value in ("&", "*"):
            self._advance()
            if self.language == "rust":
                self._match("IDENT", "mut")
            return self._parse_unary(**kw)
        # C-style cast `(double) x` or `(int) x`
        if self.language in ("java", "csharp", "cpp") and tok.value == "(":
            saved = self._save()
            self._advance()
            cast_type = self._try_parse_type()
            if (
                cast_type is not None
                and cast_type in (INT_TYPE, FLOAT_TYPE)
                and self._match("PUNC", ")")
                and self._peek().kind in ("IDENT", "INT", "FLOAT", "PUNC")
                and self._peek().value not in (")", ";", ",")
            ):
                operand = self._parse_unary(**kw)
                fn_name = "float" if cast_type == FLOAT_TYPE else "int"
                return Call(func=fn_name, args=[operand], lineno=tok.line)
            self._restore(saved)
        return self._parse_cast(**kw)

    def _parse_cast(self, **kw: bool) -> Expr:
        expr = self._parse_postfix(**kw)
        # Rust / TS `expr as f64` / `expr as i64` / `expr as number`
        if self.language in ("rust", "ts") and self._match("IDENT", "as"):
            target_t = self._parse_type()
            if target_t == FLOAT_TYPE:
                return Call("float", [expr], lineno=expr.lineno)
            if target_t == INT_TYPE:
                return Call("int", [expr], lineno=expr.lineno)
        return expr

    def _parse_postfix(self, **kw: bool) -> Expr:
        expr = self._parse_primary(**kw)
        while True:
            raw_tok = self._peek_raw()
            tok = self._peek()
            # Function call (do not cross a newline for `(` unless there's no newline, to avoid ASI issues)
            if raw_tok.kind == "PUNC" and raw_tok.value == "(":
                args = self._parse_call_args()
                expr = self._make_call(expr, args, raw_tok.line)
                continue
            # Indexing `expr[idx]` (same line)
            if raw_tok.kind == "PUNC" and raw_tok.value == "[":
                self._advance()
                idx = self._parse_expr()
                self._expect("PUNC", "]")
                expr = Index(target=expr, index=idx, lineno=raw_tok.line)
                continue
            # Member access / method call: `.`, `?.`, `->` (PHP/C++), `::` (C++/Rust) — allowed across newlines!
            if tok.kind == "OP" and (
                tok.value in (".", "?.")
                or (self.language in ("php", "cpp") and tok.value == "->")
                or (self.language in ("cpp", "rust") and tok.value == "::")
            ):
                if self.language == "php" and tok.value == ".":
                    break  # PHP `.` is string concatenation!
                if kw.get("stop_at_range") and tok.value in ("..", "..="):
                    break
                sep = self._advance().value
                member = self._expect("IDENT").value
                if self._peek_raw().value == "(":
                    args = self._parse_call_args()
                    expr = self._normalize_method_call(expr, member, args, sep, tok.line)
                else:
                    expr = self._normalize_attr(expr, member, tok.line)
                continue
            break
        return expr

    def _parse_call_args(self) -> list[Expr]:
        self._expect("PUNC", "(")
        args: list[Expr] = []
        if self._peek().value != ")":
            args.append(self._parse_expr())
            while self._match("PUNC", ","):
                if self._peek().value == ")":
                    break
                args.append(self._parse_expr())
        self._expect("PUNC", ")")
        return args

    def _make_call(self, callee: Expr, args: list[Expr], lineno: int) -> Expr:
        if isinstance(callee, Var):
            name = callee.name
            # C++ std::string("hi") -> "hi"
            if name == "string" and len(args) == 1:
                return args[0]
            # Kotlin listOf / mutableListOf / arrayOf
            if self.language == "kotlin" and name in ("listOf", "mutableListOf", "arrayOf"):
                return ListLit(elements=args, lineno=lineno)
            # PHP array(...)
            if self.language == "php" and name == "array":
                return ListLit(elements=args, lineno=lineno)
            # PHP builtins
            if self.language == "php":
                php_map = {
                    "count": "len",
                    "strlen": "len",
                    "intval": "int",
                    "floatval": "float",
                    "strval": "str",
                    "abs": "abs",
                    "min": "min",
                    "max": "max",
                    "floor": "floor",
                    "ceil": "ceil",
                    "sqrt": "sqrt",
                    "pow": "pow",
                    "round": "round",
                }
                if name in php_map:
                    return Call(php_map[name], args, lineno=lineno)
                if name == "strtoupper" and len(args) == 1:
                    return MethodCall(args[0], "upper", [], lineno=lineno)
                if name == "strtolower" and len(args) == 1:
                    return MethodCall(args[0], "lower", [], lineno=lineno)
                if name == "trim" and len(args) == 1:
                    return MethodCall(args[0], "trim", [], lineno=lineno)
                if name == "str_contains" and len(args) == 2:
                    return MethodCall(args[0], "contains", [args[1]], lineno=lineno)
                if name == "array_push" and len(args) == 2:
                    return MethodCall(args[0], "push", [args[1]], lineno=lineno)
            # JS/TS builtins
            if self.language in ("js", "ts"):
                js_map = {
                    "Number": "float",
                    "parseInt": "int",
                    "parseFloat": "float",
                    "String": "str",
                    "Boolean": "bool",
                }
                if name in js_map:
                    return Call(js_map[name], args[:1], lineno=lineno)
            # Go type conversions
            if self.language == "go":
                if name in ("float64", "float32"):
                    return Call("float", args, lineno=lineno)
                if name in ("int", "int64", "int32"):
                    return Call("int", args, lineno=lineno)
                if name == "string":
                    return Call("str", args, lineno=lineno)
            # Go NewClassName(...) constructor call
            if self.language == "go" and name.startswith("New") and name[3:] in self.classes:
                return NewObj(class_name=name[3:], args=args, lineno=lineno)
            # Kotlin / C++ / Rust constructor call
            if name in self.classes:
                return NewObj(class_name=name, args=args, lineno=lineno)
            return Call(func=name, args=args, lineno=lineno)
        raise ConversionError(f"Unsupported call expression at line {lineno}.")

    def _normalize_attr(self, target: Expr, member: str, lineno: int) -> Expr:
        # Length properties: arr.length (JS/TS/Java/Kotlin), arr.Count / s.Length (C#)
        if member in ("length", "Length", "Count"):
            return Call("len", [target], lineno=lineno)
        # Math.PI / Math.E
        if isinstance(target, Var) and target.name in ("Math", "math"):
            if member in ("PI", "Pi"):
                return Literal(3.141592653589793, lineno=lineno)
            if member == "E":
                return Literal(2.718281828459045, lineno=lineno)
        return Attr(target=target, name=member, lineno=lineno)

    def _normalize_method_call(
        self, target: Expr, member: str, args: list[Expr], sep: str, lineno: int
    ) -> Expr:
        # C++ std::string("x") / std::abs / std::pow / std::floor / std::sqrt / std::to_string / std::min / std::max
        if isinstance(target, Var) and target.name == "std" and sep == "::":
            if member == "string" and len(args) == 1:
                return args[0]
            if member == "to_string":
                return Call("str", args, lineno=lineno)
            if member in ("stoi", "stol", "stoll"):
                return Call("int", args, lineno=lineno)
            if member in ("stod", "stof"):
                return Call("float", args, lineno=lineno)
            if member in ("abs", "min", "max", "floor", "ceil", "sqrt", "pow", "round"):
                return Call(member, args, lineno=lineno)

        # Rust ClassName::new(...) / HashMap::new() / HashMap::from([...]) / Vec::new()
        if isinstance(target, Var) and sep == "::":
            if target.name == "HashMap" and member == "new" and not args:
                return MapLit(entries=[], lineno=lineno)
            if target.name == "HashMap" and member == "from" and len(args) == 1 and isinstance(args[0], ListLit):
                entries: list[tuple[Expr, Expr]] = []
                for item in args[0].elements:
                    if isinstance(item, ListLit) and len(item.elements) == 2:
                        entries.append((item.elements[0], item.elements[1]))
                return MapLit(entries=entries, lineno=lineno)
            if target.name == "Vec" and member == "new" and not args:
                return ListLit(elements=[], lineno=lineno)
            if member == "new" and target.name in self.classes:
                return NewObj(class_name=target.name, args=args, lineno=lineno)

        # Java Arrays.asList / List.of / Map.of / Collections.sort|reverse
        if self.language == "java" and isinstance(target, Var):
            if target.name in ("Arrays", "List") and member in ("asList", "of"):
                return ListLit(elements=args, lineno=lineno)
            if target.name == "Map" and member == "of" and len(args) % 2 == 0:
                entries = [(args[i], args[i + 1]) for i in range(0, len(args), 2)]
                return MapLit(entries=entries, lineno=lineno)
            if target.name == "Collections" and member in ("sort", "reverse") and len(args) == 1:
                return MethodCall(args[0], member, [], lineno=lineno)

        # Math.* / math.* (JS/TS/Java/C#/Go)
        if isinstance(target, Var) and target.name in ("Math", "math"):
            lower = member.lower()
            if lower in ("abs", "min", "max", "floor", "ceil", "sqrt", "pow", "round"):
                return Call(lower, args, lineno=lineno)

        # Go strings.* / strconv.*
        if self.language == "go" and isinstance(target, Var):
            if target.name == "strings":
                if member == "ToUpper" and len(args) == 1:
                    return MethodCall(args[0], "upper", [], lineno=lineno)
                if member == "ToLower" and len(args) == 1:
                    return MethodCall(args[0], "lower", [], lineno=lineno)
                if member == "TrimSpace" and len(args) == 1:
                    return MethodCall(args[0], "trim", [], lineno=lineno)
                if member == "Contains" and len(args) == 2:
                    return MethodCall(args[0], "contains", [args[1]], lineno=lineno)
                if member == "HasPrefix" and len(args) == 2:
                    return MethodCall(args[0], "starts_with", [args[1]], lineno=lineno)
                if member == "HasSuffix" and len(args) == 2:
                    return MethodCall(args[0], "ends_with", [args[1]], lineno=lineno)
                if member == "Split" and len(args) == 2:
                    return MethodCall(args[0], "split", [args[1]], lineno=lineno)
            if target.name == "strconv":
                if member == "Itoa":
                    return Call("str", args, lineno=lineno)
                if member == "Atoi":
                    return Call("int", args, lineno=lineno)

        # Java Integer.parseInt / Double.parseDouble / String.valueOf
        if self.language == "java" and isinstance(target, Var):
            if target.name == "Integer" and member == "parseInt":
                return Call("int", args, lineno=lineno)
            if target.name == "Double" and member == "parseDouble":
                return Call("float", args, lineno=lineno)
            if target.name == "String" and member == "valueOf":
                return Call("str", args, lineno=lineno)

        # Java `.equals(other)` -> Compare ==
        if member == "equals" and len(args) == 1:
            return Compare(target, "==", args[0], lineno=lineno)

        # Length methods: .size() (Java/C++/Kotlin), .len() (Rust), .length() (Java/C++)
        if member in ("size", "len", "length") and not args:
            return Call("len", [target], lineno=lineno)

        # Conversions: .to_string() / .toString() / .ToString() / .toInt() / .toDouble() / .clone()
        if member in ("to_string", "toString", "ToString") and not args:
            # Rust `"abc".to_string()` -> `"abc"`
            if isinstance(target, Literal) and isinstance(target.value, str):
                return target
            return Call("str", [target], lineno=lineno)
        if member in ("clone", "cloned", "iter") and not args and self.language == "rust":
            return target
        if member in ("toInt", "toLong") and not args:
            return Call("int", [target], lineno=lineno)
        if member in ("toDouble", "toFloat") and not args:
            return Call("float", [target], lineno=lineno)
        if member == "abs" and not args and self.language == "rust":
            return Call("abs", [target], lineno=lineno)

        # Java List.get(i) / List.set(i, v)
        if self.language == "java" and member == "get" and len(args) == 1:
            return Index(target=target, index=args[0], lineno=lineno)

        normalized = _METHOD_NORMALIZATION.get(member, member)
        return MethodCall(target=target, method=normalized, args=args, lineno=lineno)

    def _parse_primary(self, **kw: bool) -> Expr:
        tok = self._peek()

        if tok.kind == "INT":
            self._advance()
            return Literal(int(tok.value), lineno=tok.line)
        if tok.kind == "FLOAT":
            self._advance()
            return Literal(float(tok.value), lineno=tok.line)
        if tok.kind == "STRING":
            self._advance()
            return Literal(tok.value, lineno=tok.line)
        if tok.kind == "REGEX":
            self._advance()
            pat, flags = tok.value.split("\x00", 1)
            return RegexLit(pattern=pat, flags=flags, lineno=tok.line)
        if tok.kind == "TEMPLATE":
            self._advance()
            return self._parse_template_string(tok.value, tok.line, style="js")
        if tok.kind == "TEMPLATE_CS":
            self._advance()
            return self._parse_template_string(tok.value, tok.line, style="csharp")
        if tok.kind == "PHP_VAR":
            self._advance()
            name = "self" if tok.value == "this" else tok.value
            return Var(name, lineno=tok.line)

        # Inline arrow function / lambda: [async] (params) => ... or [async] x => ...
        if self.language in ("js", "ts"):
            lam = self._try_parse_arrow_lambda()
            if lam is not None:
                return lam

        # Parenthesized expression (or Rust tuple `(a, b)`)
        if tok.kind == "PUNC" and tok.value == "(":
            self._advance()
            expr = self._parse_expr()
            if self.language == "rust" and self._match("PUNC", ","):
                elts = [expr]
                if self._peek().value != ")":
                    elts.append(self._parse_expr())
                    while self._match("PUNC", ","):
                        if self._peek().value == ")":
                            break
                        elts.append(self._parse_expr())
                self._expect("PUNC", ")")
                return ListLit(elements=elts, lineno=tok.line)
            self._expect("PUNC", ")")
            return expr

        # Array literal `[1, 2, 3]`, PHP assoc array `['a' => 1]`, or Go slice literal `[]int{1, 2, 3}`
        if tok.kind == "PUNC" and tok.value == "[":
            if self.language == "go" and self._peek(1).value == "]":
                self._advance()
                self._advance()
                self._parse_type()
                return self._parse_brace_list(tok.line)
            self._advance()
            if self._peek().value == "]":
                self._advance()
                return ListLit(elements=[], lineno=tok.line)
            first = self._parse_expr()
            # PHP associative array: `['k' => 'v', ...]`
            if self.language == "php" and self._match("OP", "=>"):
                entries: list[tuple[Expr, Expr]] = [(first, self._parse_expr())]
                while self._match("PUNC", ","):
                    if self._peek().value == "]":
                        break
                    k = self._parse_expr()
                    self._expect("OP", "=>")
                    v = self._parse_expr()
                    entries.append((k, v))
                self._expect("PUNC", "]")
                return MapLit(entries=entries, lineno=tok.line)
            elements: list[Expr] = [first]
            while self._match("PUNC", ","):
                if self._peek().value == "]":
                    break
                elements.append(self._parse_expr())
            self._expect("PUNC", "]")
            return ListLit(elements=elements, lineno=tok.line)

        # Map / Object literal `{ "a": 1, "b": 2 }`
        if tok.kind == "PUNC" and tok.value == "{":
            return self._parse_map_literal(tok.line)

        if tok.kind == "IDENT":
            # Literals
            if tok.value == "true":
                self._advance()
                return Literal(True, lineno=tok.line)
            if tok.value == "false":
                self._advance()
                return Literal(False, lineno=tok.line)
            if tok.value in ("null", "nil", "nullptr", "None", "undefined"):
                self._advance()
                return Literal(None, lineno=tok.line)
            if tok.value == "this":
                self._advance()
                return Var("self", lineno=tok.line)
            if tok.value == "super":
                self._advance()
                if self._peek_raw().value == "(":
                    args = self._parse_call_args()
                    return SuperCall(method=None, args=args, lineno=tok.line)
                if self._match("OP", "."):
                    m_name = self._expect("IDENT").value
                    args = self._parse_call_args()
                    return SuperCall(method=m_name, args=args, lineno=tok.line)
                return Var("super", lineno=tok.line)

            # Rust `vec![1, 2, 3]`
            if self.language == "rust" and tok.value == "vec!":
                self._advance()
                self._expect("PUNC", "[")
                elts: list[Expr] = []
                if self._peek().value != "]":
                    elts.append(self._parse_expr())
                    while self._match("PUNC", ","):
                        if self._peek().value == "]":
                            break
                        elts.append(self._parse_expr())
                self._expect("PUNC", "]")
                return ListLit(elements=elts, lineno=tok.line)

            # C++ `static_cast<double>(x)`
            if self.language == "cpp" and tok.value == "static_cast":
                self._advance()
                self._expect("OP", "<")
                t = self._parse_type()
                self._expect_gt_for_generic()
                self._expect("PUNC", "(")
                arg = self._parse_expr()
                self._expect("PUNC", ")")
                fn = "float" if t == FLOAT_TYPE else "int"
                return Call(fn, [arg], lineno=tok.line)

            # Go `map[K]V{...}`
            if self.language == "go" and tok.value == "map" and self._peek(1).value == "[":
                self._parse_type()
                return self._parse_map_literal(tok.line)

            # `new ClassName(...)` / `new ArrayList<>()` / `new List<int> { ... }` / `new int[]{ ... }`
            if tok.value == "new":
                return self._parse_new_expr()

            # C++ `std::vector<int>{1, 2, 3}` / `std::unordered_map<K, V>{{k, v}}`
            if self.language == "cpp" and tok.value == "std" and self._peek(1).value == "::" and self._peek(2).value in ("vector", "unordered_map", "map"):
                saved = self._save()
                t = self._parse_type()
                if self._peek().value == "{":
                    if isinstance(t, MapType):
                        return self._parse_map_literal(tok.line)
                    return self._parse_brace_list(tok.line)
                self._restore(saved)

            # Kotlin `mapOf("a" to 1, ...)` / `mutableMapOf("a" to 1, ...)`
            if self.language == "kotlin" and tok.value in ("mapOf", "mutableMapOf"):
                self._advance()
                # Skip optional type params `<String, Int>`
                if self._match("OP", "<"):
                    self._parse_type()
                    while self._match("PUNC", ","):
                        self._parse_type()
                    self._expect_gt_for_generic()
                self._expect("PUNC", "(")
                entries: list[tuple[Expr, Expr]] = []
                while self._peek().kind != "EOF" and self._peek().value != ")":
                    k = self._parse_expr()
                    self._expect("IDENT", "to")
                    v = self._parse_expr()
                    entries.append((k, v))
                    if not self._match("PUNC", ","):
                        break
                self._expect("PUNC", ")")
                return MapLit(entries=entries, lineno=tok.line)

            # Go / Rust struct literal `Point{x: 1, y: 2}` / `Self { x: 1 }`
            if (
                self.language in ("go", "rust")
                and (tok.value in self.classes or (self.language == "rust" and tok.value == "Self" and self._in_class))
                and not kw.get("stop_at_brace")
                and self._peek(1).value == "{"
            ):
                raw_cls = self._advance().value
                cls_name = self._in_class if raw_cls == "Self" and self._in_class else raw_cls
                self._expect("PUNC", "{")
                args: list[Expr] = []
                while self._peek().kind != "EOF" and self._peek().value != "}":
                    if self._peek().kind == "IDENT" and self._peek(1).value == ":":
                        self._advance()
                        self._advance()
                        args.append(self._parse_expr())
                    elif self._peek().kind == "IDENT" and self._peek(1).value in (",", "}"):
                        # Rust shorthand `Self { value }`
                        v_tok = self._advance()
                        args.append(Var(v_tok.value, lineno=v_tok.line))
                    else:
                        args.append(self._parse_expr())
                    self._match("PUNC", ",")
                self._expect("PUNC", "}")
                return NewObj(class_name=cls_name, args=args, lineno=tok.line)

            self._advance()
            return Var(tok.value, lineno=tok.line)

        raise ConversionError(
            f"Unexpected token {tok.value or tok.kind!r} at line {tok.line} in {SOURCE_LANGUAGES[self.language]}."
        )

    def _parse_brace_list(self, lineno: int) -> ListLit:
        self._expect("PUNC", "{")
        elts: list[Expr] = []
        if self._peek().value != "}":
            elts.append(self._parse_expr())
            while self._match("PUNC", ","):
                if self._peek().value == "}":
                    break
                elts.append(self._parse_expr())
        self._expect("PUNC", "}")
        return ListLit(elements=elts, lineno=lineno)

    def _try_parse_arrow_lambda(self) -> Lambda | None:
        saved = self._save()
        tok = self._peek()
        try:
            is_async = False
            if tok.kind == "IDENT" and tok.value == "async":
                is_async = True
                self._advance()
            # Single unparenthesized param: `x => ...`
            if self._peek().kind == "IDENT" and self._peek(1).value == "=>":
                p_name = self._advance().value
                self._advance()  # =>
                return self._finish_lambda([Param(p_name)], is_async, tok.line)
            # Parenthesized params: `(a, b = 1) => ...`
            if self._peek().value == "(":
                self._skip_balanced("(", ")")
                if self._match("OP", ":"):
                    self._try_parse_type()
                if self._peek().value == "=>":
                    self._restore(saved)
                    if is_async:
                        self._advance()
                    params = self._parse_param_list()
                    if self._match("OP", ":"):
                        self._parse_type()
                    self._expect("OP", "=>")
                    return self._finish_lambda(params, is_async, tok.line)
            self._restore(saved)
            return None
        except ConversionError:
            self._restore(saved)
            return None

    def _finish_lambda(self, params: list[Param], is_async: bool, lineno: int) -> Lambda:
        if self._peek().value == "{":
            body = self._parse_block()
            return Lambda(params=params, body=body, expr_body=None, is_async=is_async, lineno=lineno)
        expr_body = self._parse_expr()
        return Lambda(params=params, body=[], expr_body=expr_body, is_async=is_async, lineno=lineno)

    def _parse_map_literal(self, lineno: int) -> MapLit:
        self._expect("PUNC", "{")
        entries: list[tuple[Expr, Expr]] = []
        while self._peek().kind != "EOF" and self._peek().value != "}":
            tok = self._peek()
            # C# / C++ brace-pair entry: `{ key, val }`
            if tok.kind == "PUNC" and tok.value == "{":
                self._advance()
                key = self._parse_expr()
                self._expect("PUNC", ",")
                val = self._parse_expr()
                self._expect("PUNC", "}")
                entries.append((key, val))
                if not self._match("PUNC", ","):
                    break
                continue
            # Spread entry: `{ ...obj }`
            if tok.kind == "OP" and tok.value == "...":
                self._advance()
                spread_expr = self._parse_expr()
                entries.append((Literal("...", lineno=tok.line), Spread(spread_expr, lineno=tok.line)))
                if not self._match("PUNC", ","):
                    break
                continue
            # Shorthand property: `{ url, status }` -> `"url": url`
            if tok.kind == "IDENT" and self._peek(1).value in (",", "}"):
                name = self._advance().value
                entries.append((Literal(name, lineno=tok.line), Var(name, lineno=tok.line)))
                if not self._match("PUNC", ","):
                    break
                continue
            if tok.kind == "IDENT" and self._peek(1).value == ":":
                key = Literal(self._advance().value, lineno=tok.line)
            else:
                key = self._parse_expr()
            self._expect("OP", ":")
            val = self._parse_expr()
            entries.append((key, val))
            if not self._match("PUNC", ","):
                break
        self._expect("PUNC", "}")
        return MapLit(entries=entries, lineno=lineno)

    def _parse_new_expr(self) -> Expr:
        tok = self._expect("IDENT", "new")
        t = self._parse_type()
        if isinstance(t, ListType):
            if self._peek().value == "{":
                return self._parse_brace_list(tok.line)
            if self._peek().value == "(":
                args = self._parse_call_args()
                if not args:
                    return ListLit([], lineno=tok.line)
                if len(args) == 1 and isinstance(args[0], ListLit):
                    return args[0]
                return ListLit(args, lineno=tok.line)
            return ListLit([], lineno=tok.line)
        if isinstance(t, MapType):
            if self._peek().value == "(":
                args = self._parse_call_args()
                if len(args) == 1 and isinstance(args[0], MapLit):
                    return args[0]
            if self._peek().value == "{":
                return self._parse_map_literal(tok.line)
            return MapLit([], lineno=tok.line)
        if isinstance(t, ClassType):
            args = self._parse_call_args() if self._peek().value == "(" else []
            return NewObj(class_name=t.name, args=args, lineno=tok.line)
        raise ConversionError(f"Unsupported 'new' expression at line {tok.line}.")

    def _parse_template_string(self, raw: str, lineno: int, style: str) -> InterpolatedString:
        parts: list[Expr] = []
        buf: list[str] = []
        i = 0
        n = len(raw)
        while i < n:
            is_interp = (
                (style == "js" and raw.startswith("${", i))
                or (style == "csharp" and raw[i] == "{" and not raw.startswith("{{", i))
            )
            if is_interp:
                if buf:
                    parts.append(Literal("".join(buf), lineno=lineno))
                    buf = []
                i += 2 if style == "js" else 1
                depth = 1
                start = i
                in_quote = ""
                esc = False
                while i < n and depth > 0:
                    c = raw[i]
                    if in_quote:
                        if esc:
                            esc = False
                        elif c == "\\":
                            esc = True
                        elif c == in_quote:
                            in_quote = ""
                    else:
                        if c in ("'", '"', "`"):
                            in_quote = c
                        elif c == "{":
                            depth += 1
                        elif c == "}":
                            depth -= 1
                    i += 1
                inner = raw[start : i - 1].strip()
                sub = BraceParser(inner, self.language)
                parts.append(sub._parse_expr())
                continue
            buf.append(raw[i])
            i += 1
        if buf:
            parts.append(Literal("".join(buf), lineno=lineno))
        return InterpolatedString(parts=parts, lineno=lineno)


def _rename_var_in_stmt(stmt: Stmt, old: str, new: str) -> Stmt:
    """Replace variable references `old` with `new` inside a statement tree."""
    if isinstance(stmt, VarDecl):
        if stmt.value is not None:
            stmt.value = _rename_var_in_expr(stmt.value, old, new)
    elif isinstance(stmt, Assign):
        stmt.target = _rename_var_in_expr(stmt.target, old, new)
        stmt.value = _rename_var_in_expr(stmt.value, old, new)
    elif isinstance(stmt, AugAssign):
        stmt.target = _rename_var_in_expr(stmt.target, old, new)
        stmt.value = _rename_var_in_expr(stmt.value, old, new)
    elif isinstance(stmt, Print):
        stmt.args = [_rename_var_in_expr(a, old, new) for a in stmt.args]
    elif isinstance(stmt, Return):
        if stmt.value is not None:
            stmt.value = _rename_var_in_expr(stmt.value, old, new)
    elif isinstance(stmt, ExprStmt):
        stmt.expr = _rename_var_in_expr(stmt.expr, old, new)
    elif isinstance(stmt, If):
        stmt.test = _rename_var_in_expr(stmt.test, old, new)
        stmt.body = [_rename_var_in_stmt(s, old, new) for s in stmt.body]
        stmt.elifs = [
            (_rename_var_in_expr(c, old, new), [_rename_var_in_stmt(s, old, new) for s in b])
            for c, b in stmt.elifs
        ]
        stmt.orelse = [_rename_var_in_stmt(s, old, new) for s in stmt.orelse]
    elif isinstance(stmt, While):
        stmt.test = _rename_var_in_expr(stmt.test, old, new)
        stmt.body = [_rename_var_in_stmt(s, old, new) for s in stmt.body]
    elif isinstance(stmt, ForRange):
        stmt.start = _rename_var_in_expr(stmt.start, old, new)
        stmt.stop = _rename_var_in_expr(stmt.stop, old, new)
        if stmt.step is not None:
            stmt.step = _rename_var_in_expr(stmt.step, old, new)
        stmt.body = [_rename_var_in_stmt(s, old, new) for s in stmt.body]
    elif isinstance(stmt, ForEach):
        stmt.iterable = _rename_var_in_expr(stmt.iterable, old, new)
        stmt.body = [_rename_var_in_stmt(s, old, new) for s in stmt.body]
    return stmt


def _rename_var_in_expr(expr: Expr, old: str, new: str) -> Expr:
    if isinstance(expr, Var):
        if expr.name == old:
            expr.name = new
    elif isinstance(expr, ListLit):
        expr.elements = [_rename_var_in_expr(e, old, new) for e in expr.elements]
    elif isinstance(expr, MapLit):
        expr.entries = [
            (_rename_var_in_expr(k, old, new), _rename_var_in_expr(v, old, new))
            for k, v in expr.entries
        ]
    elif isinstance(expr, BinOp):
        expr.left = _rename_var_in_expr(expr.left, old, new)
        expr.right = _rename_var_in_expr(expr.right, old, new)
    elif isinstance(expr, UnaryOp):
        expr.operand = _rename_var_in_expr(expr.operand, old, new)
    elif isinstance(expr, BoolOp):
        expr.values = [_rename_var_in_expr(v, old, new) for v in expr.values]
    elif isinstance(expr, Compare):
        expr.left = _rename_var_in_expr(expr.left, old, new)
        expr.right = _rename_var_in_expr(expr.right, old, new)
    elif isinstance(expr, Ternary):
        expr.test = _rename_var_in_expr(expr.test, old, new)
        expr.if_true = _rename_var_in_expr(expr.if_true, old, new)
        expr.if_false = _rename_var_in_expr(expr.if_false, old, new)
    elif isinstance(expr, Index):
        expr.target = _rename_var_in_expr(expr.target, old, new)
        expr.index = _rename_var_in_expr(expr.index, old, new)
    elif isinstance(expr, Slice):
        expr.target = _rename_var_in_expr(expr.target, old, new)
        if expr.start is not None:
            expr.start = _rename_var_in_expr(expr.start, old, new)
        if expr.stop is not None:
            expr.stop = _rename_var_in_expr(expr.stop, old, new)
    elif isinstance(expr, Attr):
        expr.target = _rename_var_in_expr(expr.target, old, new)
    elif isinstance(expr, Call):
        expr.args = [_rename_var_in_expr(a, old, new) for a in expr.args]
    elif isinstance(expr, MethodCall):
        expr.target = _rename_var_in_expr(expr.target, old, new)
        expr.args = [_rename_var_in_expr(a, old, new) for a in expr.args]
    elif isinstance(expr, NewObj):
        expr.args = [_rename_var_in_expr(a, old, new) for a in expr.args]
    elif isinstance(expr, InterpolatedString):
        expr.parts = [_rename_var_in_expr(p, old, new) for p in expr.parts]
    return expr
