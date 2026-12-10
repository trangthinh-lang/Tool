"""Semantic analysis, type inference, and block-scope hoisting for the IR."""

from __future__ import annotations

from dataclasses import dataclass, field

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
    is_numeric,
    is_unknown,
    merge_types,
)

_INT_DIV_SOURCES = frozenset({"java", "csharp", "go", "cpp", "rust", "kotlin"})

_KNOWN_RUNTIME_GLOBALS = frozenset(
    {
        "require",
        "module",
        "exports",
        "process",
        "console",
        "JSON",
        "Date",
        "Math",
        "Buffer",
        "URL",
        "URLSearchParams",
        "Error",
        "Object",
        "Array",
        "Number",
        "String",
        "Boolean",
        "Promise",
        "RegExp",
        "Map",
        "Set",
        "fetch",
        "decodeURIComponent",
        "encodeURIComponent",
        "setTimeout",
        "setInterval",
        "clearTimeout",
        "clearInterval",
        "window",
        "document",
        "location",
        "localStorage",
        "WebSocket",
        "globalThis",
        # Python / general stdlib names
        "os",
        "sys",
        "re",
        "json",
        "time",
        "datetime",
        "hmac",
        "hashlib",
        "urllib",
        "asyncio",
        "math",
        "random",
        "pathlib",
        "open",
        "range",
        "list",
        "dict",
        "set",
        "tuple",
        "any",
        "all",
        "enumerate",
        "zip",
        "reversed",
        "input",
        "prompt",
    }
)


@dataclass
class AnalysisResult:
    expr_types: dict[int, IRType] = field(default_factory=dict)
    func_param_types: dict[str, list[IRType]] = field(default_factory=dict)
    func_return_types: dict[str, IRType] = field(default_factory=dict)
    class_field_types: dict[str, dict[str, IRType]] = field(default_factory=dict)
    method_param_types: dict[tuple[str, str], list[IRType]] = field(default_factory=dict)
    method_return_types: dict[tuple[str, str], IRType] = field(default_factory=dict)
    # Per statement list (keyed by id(stmt)), variables to hoist right before that stmt: [(name, type)]
    hoisted_before: dict[int, list[tuple[str, IRType]]] = field(default_factory=dict)
    # Inferred variable type for each VarDecl / first Assign (keyed by id(stmt))
    stmt_var_types: dict[int, IRType] = field(default_factory=dict)
    # Feature flags for smart imports/includes in codegen
    uses_list: bool = False
    uses_map: bool = False
    uses_math: bool = False
    uses_strings: bool = False
    uses_strconv: bool = False
    uses_sort: bool = False
    uses_print: bool = False
    uses_input: bool = False
    uses_exceptions: bool = False


class Analyzer:
    def __init__(self, program: Program, source_language: str, target: str) -> None:
        self.program = program
        self.source_language = source_language
        self.target = target
        self.is_static = target in STATIC_TARGETS
        self.result = AnalysisResult()

        self.classes: dict[str, ClassDef] = {c.name: c for c in program.classes}
        self.enums: dict[str, EnumDef] = {e.name: e for e in program.enums}
        self.functions: dict[str, FuncDef] = {f.name: f for f in program.functions}

        # Seed function and class signatures from explicit annotations
        for fn in program.functions:
            self.result.func_param_types[fn.name] = [
                p.type_hint if p.type_hint is not None else UNKNOWN_TYPE for p in fn.params
            ]
            self.result.func_return_types[fn.name] = (
                fn.return_type if fn.return_type is not None else UNKNOWN_TYPE
            )

        for cls in program.classes:
            fmap: dict[str, IRType] = {}
            for fld in cls.fields:
                fmap[fld.name] = fld.type_hint if fld.type_hint is not None else UNKNOWN_TYPE
            self.result.class_field_types[cls.name] = fmap
            if cls.constructor is not None:
                self.result.method_param_types[(cls.name, "__init__")] = [
                    p.type_hint if p.type_hint is not None else UNKNOWN_TYPE
                    for p in cls.constructor.params
                ]
                self.result.method_return_types[(cls.name, "__init__")] = VOID_TYPE
            for m in cls.methods:
                self.result.method_param_types[(cls.name, m.name)] = [
                    p.type_hint if p.type_hint is not None else UNKNOWN_TYPE for p in m.params
                ]
                self.result.method_return_types[(cls.name, m.name)] = (
                    m.return_type if m.return_type is not None else UNKNOWN_TYPE
                )

    def analyze(self) -> AnalysisResult:
        # Phase 1: Fixed-point type inference (up to 6 passes for call-site & container propagation)
        for _ in range(6):
            changed = False
            changed |= self._infer_pass(strict=False)
            if not changed:
                break

        # Default void for functions/methods that never return a value
        for fn in self.program.functions:
            if self.result.func_return_types[fn.name] == UNKNOWN_TYPE:
                if not _has_value_return(fn.body):
                    self.result.func_return_types[fn.name] = VOID_TYPE
        for cls in self.program.classes:
            for m in cls.methods:
                key = (cls.name, m.name)
                if self.result.method_return_types[key] == UNKNOWN_TYPE:
                    if not _has_value_return(m.body):
                        self.result.method_return_types[key] = VOID_TYPE

        # Normalize int division from C-like sources once types are known
        if self.source_language in _INT_DIV_SOURCES:
            self._rewrite_source_int_division()

        # Phase 2: Final strict validation & block-hoisting pass
        self._infer_pass(strict=True)
        return self.result

    def _infer_pass(self, strict: bool) -> bool:
        changed = False
        top_scope: list[dict[str, IRType]] = [{}]

        # Analyze top-level statements first so call sites seed function parameter types
        changed |= self._analyze_block(
            self.program.statements, top_scope, current_func=None, current_class=None, strict=strict
        )

        # Analyze functions
        for fn in self.program.functions:
            fn_scope: list[dict[str, IRType]] = [dict(top_scope[0])]
            param_types = self.result.func_param_types[fn.name]
            for idx, p in enumerate(fn.params):
                if p.default is not None:
                    dt = self._infer_expr(p.default, fn_scope, None, strict=False)
                    if param_types[idx] == UNKNOWN_TYPE and dt != UNKNOWN_TYPE:
                        param_types[idx] = dt
                        changed = True
                fn_scope[0][p.name] = param_types[idx]
            changed |= self._analyze_block(
                fn.body, fn_scope, current_func=fn.name, current_class=None, strict=strict
            )

        # Analyze classes
        for cls in self.program.classes:
            fmap = self.result.class_field_types[cls.name]
            for fld in cls.fields:
                if fld.default is not None:
                    dt = self._infer_expr(fld.default, [{}], None, strict=False)
                    if fmap.get(fld.name, UNKNOWN_TYPE) == UNKNOWN_TYPE and dt != UNKNOWN_TYPE:
                        fmap[fld.name] = dt
                        changed = True

            if cls.constructor is not None:
                c_key = (cls.name, "__init__")
                c_params = self.result.method_param_types[c_key]
                c_scope: list[dict[str, IRType]] = [{"self": ClassType(cls.name)}]
                for idx, p in enumerate(cls.constructor.params):
                    c_scope[0][p.name] = c_params[idx]
                changed |= self._analyze_block(
                    cls.constructor.body,
                    c_scope,
                    current_func=None,
                    current_class=cls.name,
                    current_method="__init__",
                    strict=strict,
                )

            for m in cls.methods:
                m_key = (cls.name, m.name)
                m_params = self.result.method_param_types[m_key]
                m_scope: list[dict[str, IRType]] = [{"self": ClassType(cls.name)}]
                for idx, p in enumerate(m.params):
                    m_scope[0][p.name] = m_params[idx]
                changed |= self._analyze_block(
                    m.body,
                    m_scope,
                    current_func=None,
                    current_class=cls.name,
                    current_method=m.name,
                    strict=strict,
                )

        return changed

    def _lookup(self, name: str, scopes: list[dict[str, IRType]]) -> IRType | None:
        for scope in reversed(scopes):
            if name in scope:
                return scope[name]
        return None

    def _set_existing(self, name: str, t: IRType, scopes: list[dict[str, IRType]]) -> bool:
        for scope in reversed(scopes):
            if name in scope:
                scope[name] = t
                return True
        return False

    def _analyze_block(
        self,
        stmts: list[Stmt],
        scopes: list[dict[str, IRType]],
        current_func: str | None,
        current_class: str | None,
        current_method: str | None = None,
        strict: bool = False,
    ) -> bool:
        changed = False
        known_in_enclosing = set().union(*scopes)

        for idx, stmt in enumerate(stmts):
            # Detect variables assigned inside if/while/for/try that are read in later statements
            if isinstance(stmt, (If, While, ForRange, ForEach, ForCStyle, TryCatch)):
                assigned_inside = _collect_assigned_var_names(stmt) - known_in_enclosing
                if assigned_inside:
                    used_later = _collect_used_names_in_stmts(stmts[idx + 1 :])
                    to_hoist = sorted(assigned_inside & used_later)
                    if to_hoist:
                        # Pre-register in current scope so inner branches assign rather than re-declare
                        for name in to_hoist:
                            if name not in scopes[-1]:
                                scopes[-1][name] = UNKNOWN_TYPE
                                known_in_enclosing.add(name)

            changed |= self._analyze_stmt(
                stmt,
                scopes,
                current_func=current_func,
                current_class=current_class,
                current_method=current_method,
                strict=strict,
            )

            # Record finalized hoisted variable types after analyzing the branch
            if isinstance(stmt, (If, While, ForRange, ForEach, ForCStyle, TryCatch)):
                assigned_inside = _collect_assigned_var_names(stmt)
                used_later = _collect_used_names_in_stmts(stmts[idx + 1 :])
                hoisted_entries: list[tuple[str, IRType]] = []
                for name in sorted(assigned_inside & used_later):
                    t = scopes[-1].get(name)
                    if t is not None and name not in _pre_existing(scopes[:-1]):
                        # Only hoist if it wasn't declared by a statement *before* idx
                        if name not in _collect_declared_before(stmts[:idx]):
                            hoisted_entries.append((name, t))
                if hoisted_entries:
                    self.result.hoisted_before[id(stmt)] = hoisted_entries

            if isinstance(stmt, ImportStmt):
                if stmt.alias:
                    known_in_enclosing.add(stmt.alias)
                for orig, alias in stmt.names:
                    known_in_enclosing.add(alias or orig)
            elif isinstance(stmt, DestructureObj):
                for _k, local_name, _d in stmt.bindings:
                    known_in_enclosing.add(local_name)
            elif isinstance(stmt, DestructureList):
                for name in stmt.names:
                    known_in_enclosing.add(name)
            elif isinstance(stmt, VarDecl):
                known_in_enclosing.add(stmt.name)
            elif isinstance(stmt, Assign) and isinstance(stmt.target, Var):
                known_in_enclosing.add(stmt.target.name)
            elif isinstance(stmt, FuncDef):
                known_in_enclosing.add(stmt.name)
            elif isinstance(stmt, EnumDef):
                known_in_enclosing.add(stmt.name)

        # Update stmt_var_types from refined scope types (e.g. empty [] refined by .push())
        for stmt in stmts:
            if isinstance(stmt, VarDecl) and stmt.name in scopes[-1]:
                refined = scopes[-1][stmt.name]
                if not is_unknown(refined):
                    self.result.stmt_var_types[id(stmt)] = refined
            elif isinstance(stmt, Assign) and isinstance(stmt.target, Var) and stmt.target.name in scopes[-1]:
                refined = scopes[-1][stmt.target.name]
                if not is_unknown(refined):
                    self.result.stmt_var_types[id(stmt)] = refined

        return changed

    def _analyze_stmt(
        self,
        stmt: Stmt,
        scopes: list[dict[str, IRType]],
        current_func: str | None,
        current_class: str | None,
        current_method: str | None,
        strict: bool,
    ) -> bool:
        changed = False

        if isinstance(stmt, ImportStmt):
            if stmt.alias:
                scopes[-1][stmt.alias] = UNKNOWN_TYPE
            for orig, alias in stmt.names:
                scopes[-1][alias or orig] = UNKNOWN_TYPE
            return changed

        if isinstance(stmt, DestructureObj):
            self._infer_expr(stmt.value, scopes, current_class, strict)
            for _src_key, local_name, default_expr in stmt.bindings:
                dt = (
                    self._infer_expr(default_expr, scopes, current_class, strict)
                    if default_expr is not None
                    else UNKNOWN_TYPE
                )
                if scopes[-1].get(local_name) != dt:
                    scopes[-1][local_name] = dt
                    changed = True
            return changed

        if isinstance(stmt, DestructureList):
            vt = self._infer_expr(stmt.value, scopes, current_class, strict)
            et = vt.element if isinstance(vt, ListType) else UNKNOWN_TYPE
            for name in stmt.names:
                if scopes[-1].get(name) != et:
                    scopes[-1][name] = et
                    changed = True
            return changed

        if isinstance(stmt, ImportStmt):
            if stmt.alias:
                scopes[-1][stmt.alias] = UNKNOWN_TYPE
            for orig, alias in stmt.names:
                scopes[-1][alias or orig] = UNKNOWN_TYPE
            return changed

        if isinstance(stmt, DestructureObj):
            self._infer_expr(stmt.value, scopes, current_class, strict)
            for _src_key, local_name, default_expr in stmt.bindings:
                dt = (
                    self._infer_expr(default_expr, scopes, current_class, strict)
                    if default_expr is not None
                    else UNKNOWN_TYPE
                )
                if scopes[-1].get(local_name) != dt:
                    scopes[-1][local_name] = dt
                    changed = True
            return changed

        if isinstance(stmt, DestructureList):
            vt = self._infer_expr(stmt.value, scopes, current_class, strict)
            et = vt.element if isinstance(vt, ListType) else UNKNOWN_TYPE
            for name in stmt.names:
                if scopes[-1].get(name) != et:
                    scopes[-1][name] = et
                    changed = True
            return changed

        if isinstance(stmt, VarDecl):
            inferred = (
                self._infer_expr(stmt.value, scopes, current_class, strict)
                if stmt.value is not None
                else UNKNOWN_TYPE
            )
            final_type = inferred
            if stmt.type_hint is not None and not is_unknown(stmt.type_hint):
                final_type = stmt.type_hint
            elif stmt.type_hint is not None and is_unknown(inferred):
                final_type = stmt.type_hint

            if strict and self.is_static and final_type == NULL_TYPE and stmt.type_hint is None:
                raise ConversionError(
                    f"Null assignment to '{stmt.name}' needs an explicit type in {SOURCE_LANGUAGES[self.target]}."
                )

            existing = scopes[-1].get(stmt.name)
            if existing is not None and not is_unknown(existing) and not is_unknown(final_type):
                merged = merge_types(existing, final_type)
                if strict and self.is_static and merged == UNKNOWN_TYPE:
                    raise ConversionError(
                        f"Assignment changes the inferred type of '{stmt.name}', "
                        f"which is not supported for {SOURCE_LANGUAGES[self.target]}."
                    )
                if merged != existing:
                    scopes[-1][stmt.name] = merged
                    changed = True
                final_type = merged
            else:
                if existing != final_type:
                    changed = True
                scopes[-1][stmt.name] = final_type

            self.result.stmt_var_types[id(stmt)] = scopes[-1][stmt.name]
            self._record_type_flags(scopes[-1][stmt.name])
            return changed

        if isinstance(stmt, Assign):
            val_type = self._infer_expr(stmt.value, scopes, current_class, strict)
            if isinstance(stmt.target, Var):
                name = stmt.target.name
                existing = self._lookup(name, scopes)
                if strict and self.is_static and val_type == NULL_TYPE and (existing is None or existing == UNKNOWN_TYPE):
                    raise ConversionError(
                        f"Cannot infer a portable type for null assignment to '{name}' in {SOURCE_LANGUAGES[self.target]}."
                    )
                if existing is None:
                    scopes[-1][name] = val_type
                    self.result.stmt_var_types[id(stmt)] = val_type
                    changed = True
                elif is_unknown(existing) and not is_unknown(val_type):
                    self._set_existing(name, val_type, scopes)
                    self.result.stmt_var_types[id(stmt)] = val_type
                    changed = True
                elif not is_unknown(existing) and not is_unknown(val_type) and existing != val_type:
                    merged = merge_types(existing, val_type)
                    if strict and self.is_static and merged == UNKNOWN_TYPE:
                        raise ConversionError(
                            f"Assignment changes the inferred type of '{name}', "
                            f"which is not supported for {SOURCE_LANGUAGES[self.target]}."
                        )
                    if merged != UNKNOWN_TYPE and merged != existing:
                        self._set_existing(name, merged, scopes)
                        changed = True
                    self.result.stmt_var_types[id(stmt)] = merged if merged != UNKNOWN_TYPE else val_type
                else:
                    self.result.stmt_var_types[id(stmt)] = existing
                self._record_type_flags(self.result.stmt_var_types[id(stmt)])
                return changed

            if isinstance(stmt.target, Attr):
                obj_t = self._infer_expr(stmt.target.target, scopes, current_class, strict)
                if isinstance(obj_t, ClassType) and obj_t.name in self.result.class_field_types:
                    fmap = self.result.class_field_types[obj_t.name]
                    old_t = fmap.get(stmt.target.name, UNKNOWN_TYPE)
                    new_t = merge_types(old_t, val_type)
                    if new_t != old_t and new_t != UNKNOWN_TYPE:
                        fmap[stmt.target.name] = new_t
                        changed = True
                return changed

            if isinstance(stmt.target, Index):
                target_t = self._infer_expr(stmt.target.target, scopes, current_class, strict)
                idx_t = self._infer_expr(stmt.target.index, scopes, current_class, strict)
                # Refine empty map `m[k] = v`
                if isinstance(stmt.target.target, Var):
                    var_name = stmt.target.target.name
                    if isinstance(target_t, MapType):
                        new_map = MapType(
                            merge_types(target_t.key, idx_t),
                            merge_types(target_t.value, val_type),
                        )
                        if new_map != target_t:
                            self._set_existing(var_name, new_map, scopes)
                            changed = True
                    elif isinstance(target_t, ListType):
                        new_list = ListType(merge_types(target_t.element, val_type))
                        if new_list != target_t:
                            self._set_existing(var_name, new_list, scopes)
                            changed = True
                return changed

            return changed

        if isinstance(stmt, AugAssign):
            self._infer_expr(stmt.target, scopes, current_class, strict)
            self._infer_expr(stmt.value, scopes, current_class, strict)
            return changed

        if isinstance(stmt, Print):
            self.result.uses_print = True
            for a in stmt.args:
                self._infer_expr(a, scopes, current_class, strict)
            return changed

        if isinstance(stmt, ReadInput):
            self.result.uses_input = True
            for t_expr in stmt.targets:
                if isinstance(t_expr, Var) and self._lookup(t_expr.name, scopes) is None:
                    scopes[-1][t_expr.name] = STRING_TYPE
                self._infer_expr(t_expr, scopes, current_class, strict)
            return changed

        if isinstance(stmt, Return):
            if stmt.value is not None:
                rt = self._infer_expr(stmt.value, scopes, current_class, strict)
                if current_func is not None:
                    old = self.result.func_return_types[current_func]
                    new = merge_types(old, rt)
                    if new != old and new != UNKNOWN_TYPE:
                        self.result.func_return_types[current_func] = new
                        changed = True
                elif current_class is not None and current_method is not None:
                    key = (current_class, current_method)
                    old = self.result.method_return_types.get(key, UNKNOWN_TYPE)
                    new = merge_types(old, rt)
                    if new != old and new != UNKNOWN_TYPE:
                        self.result.method_return_types[key] = new
                        changed = True
            return changed

        if isinstance(stmt, ExprStmt):
            self._infer_expr(stmt.expr, scopes, current_class, strict)
            # Propagate push()/add() element type into empty list variables
            if (
                isinstance(stmt.expr, MethodCall)
                and stmt.expr.method in ("push", "add")
                and stmt.expr.args
                and isinstance(stmt.expr.target, Var)
            ):
                var_name = stmt.expr.target.name
                cur_t = self._lookup(var_name, scopes)
                arg_t = self.result.expr_types.get(id(stmt.expr.args[0]), UNKNOWN_TYPE)
                if isinstance(cur_t, ListType) and arg_t != UNKNOWN_TYPE:
                    new_t = ListType(merge_types(cur_t.element, arg_t))
                    if new_t != cur_t:
                        self._set_existing(var_name, new_t, scopes)
                        changed = True
            return changed

        if isinstance(stmt, If):
            self._infer_expr(stmt.test, scopes, current_class, strict)
            scopes.append({})
            changed |= self._analyze_block(stmt.body, scopes, current_func, current_class, current_method, strict)
            scopes.pop()
            for cond, body in stmt.elifs:
                self._infer_expr(cond, scopes, current_class, strict)
                scopes.append({})
                changed |= self._analyze_block(body, scopes, current_func, current_class, current_method, strict)
                scopes.pop()
            if stmt.orelse:
                scopes.append({})
                changed |= self._analyze_block(stmt.orelse, scopes, current_func, current_class, current_method, strict)
                scopes.pop()
            return changed

        if isinstance(stmt, While):
            self._infer_expr(stmt.test, scopes, current_class, strict)
            scopes.append({})
            changed |= self._analyze_block(stmt.body, scopes, current_func, current_class, current_method, strict)
            scopes.pop()
            return changed

        if isinstance(stmt, ForRange):
            self._infer_expr(stmt.start, scopes, current_class, strict)
            self._infer_expr(stmt.stop, scopes, current_class, strict)
            if stmt.step is not None:
                self._infer_expr(stmt.step, scopes, current_class, strict)
            scopes.append({stmt.var: INT_TYPE})
            changed |= self._analyze_block(stmt.body, scopes, current_func, current_class, current_method, strict)
            scopes.pop()
            return changed

        if isinstance(stmt, ForEach):
            iter_t = self._infer_expr(stmt.iterable, scopes, current_class, strict)
            if isinstance(iter_t, ListType):
                elem_t = iter_t.element
            elif isinstance(iter_t, MapType):
                elem_t = iter_t.key
            elif iter_t == STRING_TYPE:
                elem_t = STRING_TYPE
            else:
                elem_t = UNKNOWN_TYPE
            scopes.append({stmt.var: elem_t})
            changed |= self._analyze_block(stmt.body, scopes, current_func, current_class, current_method, strict)
            scopes.pop()
            return changed

        if isinstance(stmt, ForCStyle):
            scopes.append({})
            if stmt.init is not None:
                changed |= self._analyze_stmt(stmt.init, scopes, current_func, current_class, current_method, strict)
            if stmt.cond is not None:
                self._infer_expr(stmt.cond, scopes, current_class, strict)
            if stmt.update is not None:
                changed |= self._analyze_stmt(stmt.update, scopes, current_func, current_class, current_method, strict)
            changed |= self._analyze_block(stmt.body, scopes, current_func, current_class, current_method, strict)
            scopes.pop()
            return changed

        if isinstance(stmt, TryCatch):
            self.result.uses_exceptions = True
            scopes.append({})
            changed |= self._analyze_block(stmt.try_body, scopes, current_func, current_class, current_method, strict)
            scopes.pop()
            if stmt.catch_body:
                c_scope: dict[str, IRType] = {}
                if stmt.err_var:
                    c_scope[stmt.err_var] = STRING_TYPE
                scopes.append(c_scope)
                changed |= self._analyze_block(stmt.catch_body, scopes, current_func, current_class, current_method, strict)
                scopes.pop()
            if stmt.finally_body:
                scopes.append({})
                changed |= self._analyze_block(stmt.finally_body, scopes, current_func, current_class, current_method, strict)
                scopes.pop()
            return changed

        if isinstance(stmt, Throw):
            self.result.uses_exceptions = True
            self._infer_expr(stmt.message, scopes, current_class, strict)
            return changed

        if isinstance(stmt, DoWhile):
            scopes.append({})
            changed |= self._analyze_block(stmt.body, scopes, current_func, current_class, current_method, strict)
            scopes.pop()
            self._infer_expr(stmt.test, scopes, current_class, strict)
            return changed

        if isinstance(stmt, Switch):
            self._infer_expr(stmt.subject, scopes, current_class, strict)
            for vals, body in stmt.cases:
                for v in vals:
                    self._infer_expr(v, scopes, current_class, strict)
                scopes.append({})
                changed |= self._analyze_block(body, scopes, current_func, current_class, current_method, strict)
                scopes.pop()
            if stmt.default:
                scopes.append({})
                changed |= self._analyze_block(stmt.default, scopes, current_func, current_class, current_method, strict)
                scopes.pop()
            return changed

        if isinstance(stmt, WithStmt):
            ctx_t = self._infer_expr(stmt.context, scopes, current_class, strict)
            w_scope: dict[str, IRType] = {}
            if stmt.var:
                w_scope[stmt.var] = ctx_t
            scopes.append(w_scope)
            changed |= self._analyze_block(stmt.body, scopes, current_func, current_class, current_method, strict)
            scopes.pop()
            return changed

        if isinstance(stmt, AssertStmt):
            self._infer_expr(stmt.test, scopes, current_class, strict)
            if stmt.message is not None:
                self._infer_expr(stmt.message, scopes, current_class, strict)
            return changed

        if isinstance(stmt, DeleteStmt):
            self._infer_expr(stmt.target, scopes, current_class, strict)
            return changed

        if isinstance(stmt, EnumDef):
            self.enums[stmt.name] = stmt
            scopes[-1][stmt.name] = ClassType(stmt.name)
            return changed

        if isinstance(stmt, FuncDef):
            scopes[-1][stmt.name] = UNKNOWN_TYPE
            self.functions[stmt.name] = stmt
            self.result.func_param_types.setdefault(
                stmt.name, [p.type_hint if p.type_hint is not None else UNKNOWN_TYPE for p in stmt.params]
            )
            self.result.func_return_types.setdefault(
                stmt.name, stmt.return_type if stmt.return_type is not None else UNKNOWN_TYPE
            )
            inner_scope: dict[str, IRType] = {}
            p_types = self.result.func_param_types[stmt.name]
            for idx, p in enumerate(stmt.params):
                inner_scope[p.name] = p_types[idx] if idx < len(p_types) else UNKNOWN_TYPE
            scopes.append(inner_scope)
            changed |= self._analyze_block(stmt.body, scopes, stmt.name, current_class, current_method, strict)
            scopes.pop()
            return changed

        if isinstance(stmt, (Break, Continue, Pass)):
            return False

        return False

    def _infer_expr(
        self,
        expr: Expr,
        scopes: list[dict[str, IRType]],
        current_class: str | None,
        strict: bool,
    ) -> IRType:
        t = self._infer_expr_inner(expr, scopes, current_class, strict)
        self.result.expr_types[id(expr)] = t
        self._record_type_flags(t)
        return t

    def _infer_expr_inner(
        self,
        expr: Expr,
        scopes: list[dict[str, IRType]],
        current_class: str | None,
        strict: bool,
    ) -> IRType:
        if isinstance(expr, Literal):
            if expr.value is None:
                return NULL_TYPE
            if isinstance(expr.value, bool):
                return BOOL_TYPE
            if isinstance(expr.value, int):
                return INT_TYPE
            if isinstance(expr.value, float):
                return FLOAT_TYPE
            if isinstance(expr.value, str):
                return STRING_TYPE
            return UNKNOWN_TYPE

        if isinstance(expr, Var):
            found = self._lookup(expr.name, scopes)
            if found is not None:
                return found
            if (
                expr.name in self.functions
                or expr.name in self.classes
                or expr.name in self.enums
                or expr.name in _KNOWN_RUNTIME_GLOBALS
            ):
                return UNKNOWN_TYPE
            if strict:
                raise ConversionError(
                    f"Unknown variable '{expr.name}' at line {expr.lineno}."
                )
            return UNKNOWN_TYPE

        if isinstance(expr, RegexLit):
            self.result.uses_strings = True
            return STRING_TYPE

        if isinstance(expr, Await):
            return self._infer_expr(expr.expr, scopes, current_class, strict)

        if isinstance(expr, Spread):
            return self._infer_expr(expr.expr, scopes, current_class, strict)

        if isinstance(expr, Lambda):
            lam_scope: dict[str, IRType] = {}
            for p in expr.params:
                lam_scope[p.name] = p.type_hint if p.type_hint is not None else UNKNOWN_TYPE
            scopes.append(lam_scope)
            if expr.expr_body is not None:
                self._infer_expr(expr.expr_body, scopes, current_class, strict)
            else:
                self._analyze_block(
                    expr.body, scopes, current_func=None, current_class=current_class, strict=strict
                )
            scopes.pop()
            return UNKNOWN_TYPE

        if isinstance(expr, InterpolatedString):
            self.result.uses_strings = True
            for p in expr.parts:
                self._infer_expr(p, scopes, current_class, strict)
            return STRING_TYPE

        if isinstance(expr, SetLit):
            self.result.uses_list = True
            elem_t: IRType = UNKNOWN_TYPE
            for e in expr.elements:
                elem_t = merge_types(elem_t, self._infer_expr(e, scopes, current_class, strict))
            return ListType(elem_t)

        if isinstance(expr, TypeOf):
            self._infer_expr(expr.operand, scopes, current_class, strict)
            return STRING_TYPE

        if isinstance(expr, InstanceOf):
            self._infer_expr(expr.operand, scopes, current_class, strict)
            return BOOL_TYPE

        if isinstance(expr, NullishCoalesce):
            lt = self._infer_expr(expr.left, scopes, current_class, strict)
            rt = self._infer_expr(expr.right, scopes, current_class, strict)
            return rt if lt in (NULL_TYPE, UNKNOWN_TYPE) else merge_types(lt, rt)

        if isinstance(expr, SuperCall):
            for a in expr.args:
                self._infer_expr(a, scopes, current_class, strict)
            return UNKNOWN_TYPE

        if isinstance(expr, ListLit):
            self.result.uses_list = True
            elem_t: IRType = UNKNOWN_TYPE
            for e in expr.elements:
                et = self._infer_expr(e, scopes, current_class, strict)
                elem_t = merge_types(elem_t, et)
            return ListType(elem_t)

        if isinstance(expr, MapLit):
            self.result.uses_map = True
            kt: IRType = UNKNOWN_TYPE
            vt: IRType = UNKNOWN_TYPE
            for k, v in expr.entries:
                kt = merge_types(kt, self._infer_expr(k, scopes, current_class, strict))
                vt = merge_types(vt, self._infer_expr(v, scopes, current_class, strict))
            return MapType(kt, vt)

        if isinstance(expr, UnaryOp):
            ot = self._infer_expr(expr.operand, scopes, current_class, strict)
            if expr.op == "not":
                return BOOL_TYPE
            if expr.op == "~":
                return INT_TYPE
            return ot

        if isinstance(expr, BoolOp):
            operand_types = [
                self._infer_expr(v, scopes, current_class, strict) for v in expr.values
            ]
            # In JS/Python `a || 'default'` returns the operand type if not all bool
            if all(t == BOOL_TYPE for t in operand_types):
                return BOOL_TYPE
            res = UNKNOWN_TYPE
            for ot in operand_types:
                if ot != UNKNOWN_TYPE:
                    res = merge_types(res, ot)
            return res if res != UNKNOWN_TYPE else BOOL_TYPE

        if isinstance(expr, Compare):
            lt = self._infer_expr(expr.left, scopes, current_class, strict)
            rt = self._infer_expr(expr.right, scopes, current_class, strict)
            if strict and expr.op in ("<", "<=", ">", ">=") and lt == STRING_TYPE and rt == STRING_TYPE:
                # Allow string ordering only when explicitly supported, keep strict check for mixed types
                pass
            if strict and expr.op in ("==", "!=", "<", "<=", ">", ">="):
                if (
                    self.is_static
                    and lt != UNKNOWN_TYPE
                    and rt != UNKNOWN_TYPE
                    and lt != rt
                    and not (is_numeric(lt) and is_numeric(rt))
                    and NULL_TYPE not in (lt, rt)
                ):
                    raise ConversionError(
                        f"Incompatible comparison types ({lt} vs {rt}) at line {expr.lineno}."
                    )
            return BOOL_TYPE

        if isinstance(expr, Ternary):
            self._infer_expr(expr.test, scopes, current_class, strict)
            t1 = self._infer_expr(expr.if_true, scopes, current_class, strict)
            t2 = self._infer_expr(expr.if_false, scopes, current_class, strict)
            return merge_types(t1, t2)

        if isinstance(expr, BinOp):
            lt = self._infer_expr(expr.left, scopes, current_class, strict)
            rt = self._infer_expr(expr.right, scopes, current_class, strict)
            if expr.op == "+":
                if lt == STRING_TYPE or rt == STRING_TYPE:
                    return STRING_TYPE
                if is_numeric(lt) and is_numeric(rt):
                    return FLOAT_TYPE if FLOAT_TYPE in (lt, rt) else INT_TYPE
                return merge_types(lt, rt)
            if expr.op == "/":
                if self.source_language in _INT_DIV_SOURCES and lt == INT_TYPE and rt == INT_TYPE:
                    return INT_TYPE
                return FLOAT_TYPE
            if expr.op == "//":
                return INT_TYPE if (lt == INT_TYPE and rt == INT_TYPE) else FLOAT_TYPE
            if expr.op == "**":
                self.result.uses_math = True
                return FLOAT_TYPE if FLOAT_TYPE in (lt, rt) else FLOAT_TYPE
            if expr.op in ("-", "*", "%"):
                if is_numeric(lt) and is_numeric(rt):
                    return FLOAT_TYPE if FLOAT_TYPE in (lt, rt) else INT_TYPE
                return merge_types(lt, rt)
            if expr.op in ("&", "|", "^", "<<", ">>"):
                return INT_TYPE
            return UNKNOWN_TYPE

        if isinstance(expr, Index):
            tt = self._infer_expr(expr.target, scopes, current_class, strict)
            self._infer_expr(expr.index, scopes, current_class, strict)
            if isinstance(tt, ListType):
                return tt.element
            if isinstance(tt, MapType):
                return tt.value
            if tt == STRING_TYPE:
                return STRING_TYPE
            return UNKNOWN_TYPE

        if isinstance(expr, Slice):
            tt = self._infer_expr(expr.target, scopes, current_class, strict)
            if expr.start is not None:
                self._infer_expr(expr.start, scopes, current_class, strict)
            if expr.stop is not None:
                self._infer_expr(expr.stop, scopes, current_class, strict)
            return tt

        if isinstance(expr, Attr):
            tt = self._infer_expr(expr.target, scopes, current_class, strict)
            if isinstance(tt, ClassType):
                cur: str | None = tt.name
                while cur is not None and cur in self.result.class_field_types:
                    if expr.name in self.result.class_field_types[cur]:
                        return self.result.class_field_types[cur][expr.name]
                    cls_obj = self.classes.get(cur)
                    cur = cls_obj.base if cls_obj else None
            return UNKNOWN_TYPE

        if isinstance(expr, NewObj):
            arg_types = [self._infer_expr(a, scopes, current_class, strict) for a in expr.args]
            cls = self.classes.get(expr.class_name)
            if cls is not None:
                c_key = (cls.name, "__init__")
                if c_key in self.result.method_param_types:
                    p_types = self.result.method_param_types[c_key]
                    for idx, at in enumerate(arg_types):
                        if idx < len(p_types) and at != UNKNOWN_TYPE:
                            merged = merge_types(p_types[idx], at)
                            if merged != UNKNOWN_TYPE:
                                p_types[idx] = merged
                else:
                    # Positional struct literal without explicit constructor
                    fmap = self.result.class_field_types[cls.name]
                    for fld, at in zip(cls.fields, arg_types):
                        if at != UNKNOWN_TYPE:
                            merged = merge_types(fmap.get(fld.name, UNKNOWN_TYPE), at)
                            if merged != UNKNOWN_TYPE:
                                fmap[fld.name] = merged
            return ClassType(expr.class_name)

        if isinstance(expr, Call):
            arg_types = [self._infer_expr(a, scopes, current_class, strict) for a in expr.args]
            fn = expr.func
            if fn in ("len", "int", "floor", "ceil", "round"):
                if fn in ("floor", "ceil", "round"):
                    self.result.uses_math = True
                if fn == "int" and arg_types and arg_types[0] == STRING_TYPE:
                    self.result.uses_strconv = True
                return INT_TYPE
            if fn in ("float", "sqrt", "pow"):
                if fn in ("sqrt", "pow"):
                    self.result.uses_math = True
                if fn == "float" and arg_types and arg_types[0] == STRING_TYPE:
                    self.result.uses_strconv = True
                return FLOAT_TYPE
            if fn == "str":
                self.result.uses_strconv = True
                return STRING_TYPE
            if fn == "bool":
                return BOOL_TYPE
            if fn == "abs":
                self.result.uses_math = True
                return arg_types[0] if arg_types else INT_TYPE
            if fn in ("min", "max"):
                self.result.uses_math = True
                res: IRType = UNKNOWN_TYPE
                for at in arg_types:
                    res = merge_types(res, at)
                return res if res != UNKNOWN_TYPE else INT_TYPE
            if fn == "sum":
                if arg_types and isinstance(arg_types[0], ListType):
                    return arg_types[0].element if arg_types[0].element != UNKNOWN_TYPE else INT_TYPE
                return INT_TYPE
            if fn == "sorted":
                self.result.uses_sort = True
                return arg_types[0] if arg_types else ListType(INT_TYPE)

            # User-defined function: propagate argument types -> param types
            if fn in self.functions:
                p_types = self.result.func_param_types[fn]
                for idx, at in enumerate(arg_types):
                    if idx < len(p_types) and at != UNKNOWN_TYPE:
                        merged = merge_types(p_types[idx], at)
                        if merged != UNKNOWN_TYPE:
                            p_types[idx] = merged
                return self.result.func_return_types[fn]

            # Variable holding a callable (e.g. `const express = require('express'); express()`)
            if self._lookup(fn, scopes) is not None or fn in _KNOWN_RUNTIME_GLOBALS:
                return UNKNOWN_TYPE

            if strict:
                raise ConversionError(
                    f"Unknown function '{fn}' at line {expr.lineno}."
                )
            return UNKNOWN_TYPE

        if isinstance(expr, MethodCall):
            tt = self._infer_expr(expr.target, scopes, current_class, strict)
            arg_types = [self._infer_expr(a, scopes, current_class, strict) for a in expr.args]
            m = expr.method

            # User class method
            if isinstance(tt, ClassType) and tt.name in self.classes:
                key = (tt.name, m)
                if key in self.result.method_param_types:
                    p_types = self.result.method_param_types[key]
                    for idx, at in enumerate(arg_types):
                        if idx < len(p_types) and at != UNKNOWN_TYPE:
                            merged = merge_types(p_types[idx], at)
                            if merged != UNKNOWN_TYPE:
                                p_types[idx] = merged
                    return self.result.method_return_types.get(key, UNKNOWN_TYPE)

            # Builtin list/string/map methods
            if m in ("upper", "lower", "trim", "replace", "join"):
                self.result.uses_strings = True
                return STRING_TYPE
            if m == "split":
                self.result.uses_strings = True
                self.result.uses_list = True
                return ListType(STRING_TYPE)
            if m in ("contains", "starts_with", "ends_with", "contains_key"):
                self.result.uses_strings = True
                return BOOL_TYPE
            if m == "index_of":
                self.result.uses_strings = True
                return INT_TYPE
            if m == "push" or (m == "add" and isinstance(tt, ListType)):
                self.result.uses_list = True
                return VOID_TYPE
            if m == "pop":
                self.result.uses_list = True
                return tt.element if isinstance(tt, ListType) else UNKNOWN_TYPE
            if m in ("sort", "reverse"):
                self.result.uses_sort = True
                return VOID_TYPE
            if m == "keys":
                self.result.uses_list = True
                return ListType(tt.key) if isinstance(tt, MapType) else ListType(STRING_TYPE)

            return UNKNOWN_TYPE

        return UNKNOWN_TYPE

    def _record_type_flags(self, t: IRType) -> None:
        if isinstance(t, ListType):
            self.result.uses_list = True
        elif isinstance(t, MapType):
            self.result.uses_map = True

    def _rewrite_source_int_division(self) -> None:
        """Convert C-like int / int -> // so target languages preserve integer division."""

        def visit_stmt(stmt: Stmt) -> None:
            if isinstance(stmt, VarDecl) and stmt.value:
                visit_expr(stmt.value)
            elif isinstance(stmt, Assign):
                visit_expr(stmt.target)
                visit_expr(stmt.value)
            elif isinstance(stmt, AugAssign):
                visit_expr(stmt.target)
                visit_expr(stmt.value)
                if stmt.op == "/":
                    lt = self.result.expr_types.get(id(stmt.target))
                    rt = self.result.expr_types.get(id(stmt.value))
                    if lt == INT_TYPE and rt == INT_TYPE:
                        stmt.op = "//"
            elif isinstance(stmt, Print):
                for a in stmt.args:
                    visit_expr(a)
            elif isinstance(stmt, Return) and stmt.value:
                visit_expr(stmt.value)
            elif isinstance(stmt, ExprStmt):
                visit_expr(stmt.expr)
            elif isinstance(stmt, If):
                visit_expr(stmt.test)
                for s in stmt.body:
                    visit_stmt(s)
                for c, b in stmt.elifs:
                    visit_expr(c)
                    for s in b:
                        visit_stmt(s)
                for s in stmt.orelse:
                    visit_stmt(s)
            elif isinstance(stmt, While):
                visit_expr(stmt.test)
                for s in stmt.body:
                    visit_stmt(s)
            elif isinstance(stmt, ForRange):
                visit_expr(stmt.start)
                visit_expr(stmt.stop)
                if stmt.step:
                    visit_expr(stmt.step)
                for s in stmt.body:
                    visit_stmt(s)
            elif isinstance(stmt, ForEach):
                visit_expr(stmt.iterable)
                for s in stmt.body:
                    visit_stmt(s)
            elif isinstance(stmt, ForCStyle):
                if stmt.init:
                    visit_stmt(stmt.init)
                if stmt.cond:
                    visit_expr(stmt.cond)
                if stmt.update:
                    visit_stmt(stmt.update)
                for s in stmt.body:
                    visit_stmt(s)
            elif isinstance(stmt, TryCatch):
                for s in stmt.try_body + stmt.catch_body + stmt.finally_body:
                    visit_stmt(s)
            elif isinstance(stmt, Throw):
                visit_expr(stmt.message)

        def visit_expr(expr: Expr) -> None:
            if isinstance(expr, BinOp):
                visit_expr(expr.left)
                visit_expr(expr.right)
                if expr.op == "/":
                    lt = self.result.expr_types.get(id(expr.left))
                    rt = self.result.expr_types.get(id(expr.right))
                    if lt == INT_TYPE and rt == INT_TYPE:
                        expr.op = "//"
            elif isinstance(expr, UnaryOp):
                visit_expr(expr.operand)
            elif isinstance(expr, BoolOp):
                for v in expr.values:
                    visit_expr(v)
            elif isinstance(expr, Compare):
                visit_expr(expr.left)
                visit_expr(expr.right)
            elif isinstance(expr, Ternary):
                visit_expr(expr.test)
                visit_expr(expr.if_true)
                visit_expr(expr.if_false)
            elif isinstance(expr, ListLit):
                for e in expr.elements:
                    visit_expr(e)
            elif isinstance(expr, MapLit):
                for k, v in expr.entries:
                    visit_expr(k)
                    visit_expr(v)
            elif isinstance(expr, Index):
                visit_expr(expr.target)
                visit_expr(expr.index)
            elif isinstance(expr, Slice):
                visit_expr(expr.target)
                if expr.start:
                    visit_expr(expr.start)
                if expr.stop:
                    visit_expr(expr.stop)
            elif isinstance(expr, Attr):
                visit_expr(expr.target)
            elif isinstance(expr, (Call, NewObj)):
                for a in expr.args:
                    visit_expr(a)
            elif isinstance(expr, MethodCall):
                visit_expr(expr.target)
                for a in expr.args:
                    visit_expr(a)
            elif isinstance(expr, InterpolatedString):
                for p in expr.parts:
                    visit_expr(p)

        for s in self.program.statements:
            visit_stmt(s)
        for fn in self.program.functions:
            for s in fn.body:
                visit_stmt(s)
        for cls in self.program.classes:
            if cls.constructor:
                for s in cls.constructor.body:
                    visit_stmt(s)
            for m in cls.methods:
                for s in m.body:
                    visit_stmt(s)


def _has_value_return(stmts: list[Stmt]) -> bool:
    for s in stmts:
        if isinstance(s, Return) and s.value is not None:
            return True
        if isinstance(s, If):
            if _has_value_return(s.body) or _has_value_return(s.orelse):
                return True
            if any(_has_value_return(b) for _, b in s.elifs):
                return True
        elif isinstance(s, (While, ForRange, ForEach, ForCStyle)):
            if _has_value_return(s.body):
                return True
        elif isinstance(s, TryCatch):
            if _has_value_return(s.try_body) or _has_value_return(s.catch_body) or _has_value_return(s.finally_body):
                return True
        elif isinstance(s, Switch):
            if any(_has_value_return(b) for _, b in s.cases) or _has_value_return(s.default):
                return True
        elif isinstance(s, (DoWhile, WithStmt)):
            if _has_value_return(s.body):
                return True
    return False


def _collect_assigned_var_names(stmt: Stmt) -> set[str]:
    names: set[str] = set()
    if isinstance(stmt, VarDecl):
        names.add(stmt.name)
    elif isinstance(stmt, DestructureObj):
        for _k, local_name, _d in stmt.bindings:
            names.add(local_name)
    elif isinstance(stmt, DestructureList):
        names.update(stmt.names)
    elif isinstance(stmt, Assign) and isinstance(stmt.target, Var):
        names.add(stmt.target.name)
    elif isinstance(stmt, If):
        for s in stmt.body:
            names |= _collect_assigned_var_names(s)
        for _, b in stmt.elifs:
            for s in b:
                names |= _collect_assigned_var_names(s)
        for s in stmt.orelse:
            names |= _collect_assigned_var_names(s)
    elif isinstance(stmt, (While, ForRange, ForEach, ForCStyle)):
        for s in stmt.body:
            names |= _collect_assigned_var_names(s)
    elif isinstance(stmt, TryCatch):
        for s in stmt.try_body + stmt.catch_body + stmt.finally_body:
            names |= _collect_assigned_var_names(s)
    return names


def _collect_declared_before(stmts: list[Stmt]) -> set[str]:
    names: set[str] = set()
    for s in stmts:
        if isinstance(s, VarDecl):
            names.add(s.name)
        elif isinstance(s, Assign) and isinstance(s.target, Var):
            names.add(s.target.name)
    return names


def _pre_existing(scopes: list[dict[str, IRType]]) -> set[str]:
    res: set[str] = set()
    for sc in scopes:
        res.update(sc.keys())
    return res


def _collect_used_names_in_stmts(stmts: list[Stmt]) -> set[str]:
    names: set[str] = set()
    for s in stmts:
        names |= _collect_used_names_in_stmt(s)
    return names


def _collect_used_names_in_stmt(stmt: Stmt) -> set[str]:
    names: set[str] = set()
    if isinstance(stmt, VarDecl) and stmt.value:
        names |= _collect_used_names_in_expr(stmt.value)
    elif isinstance(stmt, Assign):
        if not isinstance(stmt.target, Var):
            names |= _collect_used_names_in_expr(stmt.target)
        names |= _collect_used_names_in_expr(stmt.value)
    elif isinstance(stmt, AugAssign):
        names |= _collect_used_names_in_expr(stmt.target)
        names |= _collect_used_names_in_expr(stmt.value)
    elif isinstance(stmt, Print):
        for a in stmt.args:
            names |= _collect_used_names_in_expr(a)
    elif isinstance(stmt, Return) and stmt.value:
        names |= _collect_used_names_in_expr(stmt.value)
    elif isinstance(stmt, ExprStmt):
        names |= _collect_used_names_in_expr(stmt.expr)
    elif isinstance(stmt, If):
        names |= _collect_used_names_in_expr(stmt.test)
        names |= _collect_used_names_in_stmts(stmt.body)
        for c, b in stmt.elifs:
            names |= _collect_used_names_in_expr(c)
            names |= _collect_used_names_in_stmts(b)
        names |= _collect_used_names_in_stmts(stmt.orelse)
    elif isinstance(stmt, While):
        names |= _collect_used_names_in_expr(stmt.test)
        names |= _collect_used_names_in_stmts(stmt.body)
    elif isinstance(stmt, ForRange):
        names |= _collect_used_names_in_expr(stmt.start)
        names |= _collect_used_names_in_expr(stmt.stop)
        if stmt.step:
            names |= _collect_used_names_in_expr(stmt.step)
        names |= _collect_used_names_in_stmts(stmt.body)
    elif isinstance(stmt, ForEach):
        names |= _collect_used_names_in_expr(stmt.iterable)
        names |= _collect_used_names_in_stmts(stmt.body)
    elif isinstance(stmt, ForCStyle):
        if stmt.init:
            names |= _collect_used_names_in_stmt(stmt.init)
        if stmt.cond:
            names |= _collect_used_names_in_expr(stmt.cond)
        if stmt.update:
            names |= _collect_used_names_in_stmt(stmt.update)
        names |= _collect_used_names_in_stmts(stmt.body)
    elif isinstance(stmt, TryCatch):
        names |= _collect_used_names_in_stmts(stmt.try_body + stmt.catch_body + stmt.finally_body)
    elif isinstance(stmt, Throw):
        names |= _collect_used_names_in_expr(stmt.message)
    return names


def _collect_used_names_in_expr(expr: Expr) -> set[str]:
    if isinstance(expr, Var):
        return {expr.name}
    if isinstance(expr, ListLit):
        return set().union(*(_collect_used_names_in_expr(e) for e in expr.elements)) if expr.elements else set()
    if isinstance(expr, MapLit):
        res: set[str] = set()
        for k, v in expr.entries:
            res |= _collect_used_names_in_expr(k) | _collect_used_names_in_expr(v)
        return res
    if isinstance(expr, BinOp):
        return _collect_used_names_in_expr(expr.left) | _collect_used_names_in_expr(expr.right)
    if isinstance(expr, UnaryOp):
        return _collect_used_names_in_expr(expr.operand)
    if isinstance(expr, BoolOp):
        return set().union(*(_collect_used_names_in_expr(v) for v in expr.values)) if expr.values else set()
    if isinstance(expr, Compare):
        return _collect_used_names_in_expr(expr.left) | _collect_used_names_in_expr(expr.right)
    if isinstance(expr, Ternary):
        return (
            _collect_used_names_in_expr(expr.test)
            | _collect_used_names_in_expr(expr.if_true)
            | _collect_used_names_in_expr(expr.if_false)
        )
    if isinstance(expr, Index):
        return _collect_used_names_in_expr(expr.target) | _collect_used_names_in_expr(expr.index)
    if isinstance(expr, Slice):
        res = _collect_used_names_in_expr(expr.target)
        if expr.start:
            res |= _collect_used_names_in_expr(expr.start)
        if expr.stop:
            res |= _collect_used_names_in_expr(expr.stop)
        return res
    if isinstance(expr, Attr):
        return _collect_used_names_in_expr(expr.target)
    if isinstance(expr, (Call, NewObj)):
        return set().union(*(_collect_used_names_in_expr(a) for a in expr.args)) if expr.args else set()
    if isinstance(expr, MethodCall):
        res = _collect_used_names_in_expr(expr.target)
        for a in expr.args:
            res |= _collect_used_names_in_expr(a)
        return res
    if isinstance(expr, InterpolatedString):
        return set().union(*(_collect_used_names_in_expr(p) for p in expr.parts)) if expr.parts else set()
    if isinstance(expr, Await):
        return _collect_used_names_in_expr(expr.expr)
    if isinstance(expr, Spread):
        return _collect_used_names_in_expr(expr.expr)
    if isinstance(expr, Lambda):
        param_names = {p.name for p in expr.params}
        used = (
            _collect_used_names_in_expr(expr.expr_body)
            if expr.expr_body is not None
            else _collect_used_names_in_stmts(expr.body)
        )
        return used - param_names
    return set()
