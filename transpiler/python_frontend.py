"""Python AST -> IR frontend."""

from __future__ import annotations

import ast

from transpiler.errors import ConversionError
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
    Expr,
    ExprStmt,
    FieldDef,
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
    Param,
    Pass,
    Print,
    Program,
    Return,
    SetLit,
    Slice,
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


_METHOD_ALIASES = {
    "append": "push",
    "pop": "pop",
    "upper": "upper",
    "lower": "lower",
    "strip": "trim",
    "startswith": "starts_with",
    "endswith": "ends_with",
    "replace": "replace",
    "split": "split",
    "join": "join",
    "sort": "sort",
    "reverse": "reverse",
    "keys": "keys",
    "clear": "clear",
    "find": "index_of",
}

_MATH_FUNCS = {
    "sqrt": "sqrt",
    "floor": "floor",
    "ceil": "ceil",
    "fabs": "abs",
    "pow": "pow",
}

_BUILTIN_FUNCS = {
    "len",
    "abs",
    "min",
    "max",
    "sum",
    "int",
    "float",
    "str",
    "bool",
    "round",
    "pow",
    "sorted",
}


class PythonFrontend:
    def __init__(self) -> None:
        self._class_names: set[str] = set()
        self._temp_counter = 0

    def parse(self, source: str) -> Program:
        try:
            module = ast.parse(source)
        except SyntaxError as exc:
            location = f" at line {exc.lineno}" if exc.lineno else ""
            raise ConversionError(
                f"Invalid Python syntax{location}: {exc.msg}"
            ) from exc

        # Pre-collect class names so calls to ClassName(...) become NewObj.
        for node in module.body:
            if isinstance(node, ast.ClassDef):
                self._class_names.add(node.name)

        classes: list[ClassDef] = []
        functions: list[FuncDef] = []
        statements: list[Stmt] = []

        for node in module.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imp = self._convert_import(node)
                if imp is not None:
                    statements.append(imp)
                continue
            if isinstance(node, ast.ClassDef):
                classes.append(self._convert_class(node))
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(self._convert_function(node))
                continue
            if isinstance(node, ast.If) and self._is_main_guard(node):
                statements.extend(self._convert_block(node.body))
                continue
            statements.extend(self._convert_stmt(node))

        return Program(classes=classes, functions=functions, statements=statements)

    def _next_temp(self, prefix: str = "_tmp") -> str:
        self._temp_counter += 1
        return f"{prefix}_{self._temp_counter}"

    def _convert_import(self, node: ast.Import | ast.ImportFrom) -> ImportStmt | None:
        ignored_modules = {"math", "typing", "__future__", "dataclasses"}
        if isinstance(node, ast.Import):
            alias = node.names[0]
            if alias.name.split(".")[0] in ignored_modules:
                return None
            return ImportStmt(module=alias.name, alias=alias.asname or alias.name, lineno=node.lineno)
        mod = node.module or ""
        if mod.split(".")[0] in ignored_modules:
            return None
        return ImportStmt(
            module=mod,
            names=[(a.name, a.asname) for a in node.names],
            lineno=node.lineno,
        )

    @staticmethod
    def _is_main_guard(node: ast.If) -> bool:
        return (
            isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
            and len(node.test.ops) == 1
            and isinstance(node.test.ops[0], ast.Eq)
            and len(node.test.comparators) == 1
            and isinstance(node.test.comparators[0], ast.Constant)
            and node.test.comparators[0].value == "__main__"
        )

    def _convert_type(self, node: ast.expr | None) -> IRType | None:
        if node is None:
            return None
        if isinstance(node, ast.Constant) and node.value is None:
            return VOID_TYPE
        if isinstance(node, ast.Name):
            mapping: dict[str, IRType] = {
                "int": INT_TYPE,
                "float": FLOAT_TYPE,
                "str": STRING_TYPE,
                "bool": BOOL_TYPE,
                "None": VOID_TYPE,
                "Any": UNKNOWN_TYPE,
                "list": ListType(UNKNOWN_TYPE),
                "dict": MapType(UNKNOWN_TYPE, UNKNOWN_TYPE),
            }
            if node.id in mapping:
                return mapping[node.id]
            if node.id in self._class_names:
                return ClassType(node.id)
            return ClassType(node.id)
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            container = node.value.id.lower()
            if container == "list":
                elem = self._convert_type(node.slice) or UNKNOWN_TYPE
                return ListType(elem)
            if container == "dict" and isinstance(node.slice, ast.Tuple) and len(node.slice.elts) == 2:
                k = self._convert_type(node.slice.elts[0]) or UNKNOWN_TYPE
                v = self._convert_type(node.slice.elts[1]) or UNKNOWN_TYPE
                return MapType(k, v)
            if container == "optional":
                return self._convert_type(node.slice)
        return None

    def _convert_class(self, node: ast.ClassDef) -> ClassDef:
        base_name: str | None = None
        if node.bases:
            if len(node.bases) > 1:
                self._unsupported(node, "multiple class inheritance")
            base_node = node.bases[0]
            if isinstance(base_node, ast.Name):
                base_name = base_node.id
            elif isinstance(base_node, ast.Attribute):
                base_name = base_node.attr
            else:
                self._unsupported(node, "complex base class expression")
        fields: list[FieldDef] = []
        seen_fields: set[str] = set()
        constructor: FuncDef | None = None
        methods: list[FuncDef] = []

        for item in node.body:
            if (
                isinstance(item, ast.Expr)
                and isinstance(item.value, ast.Constant)
                and isinstance(item.value.value, str)
            ):
                continue
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                f_type = self._convert_type(item.annotation)
                default = self._convert_expr(item.value) if item.value else None
                fields.append(FieldDef(name=item.target.id, type_hint=f_type, default=default))
                seen_fields.add(item.target.id)
            elif isinstance(item, ast.FunctionDef):
                fn = self._convert_function(item, is_method=True)
                if item.name == "__init__":
                    constructor = fn
                    # Discover self.<field> = ... assignments
                    for stmt in fn.body:
                        if (
                            isinstance(stmt, Assign)
                            and isinstance(stmt.target, Attr)
                            and isinstance(stmt.target.target, Var)
                            and stmt.target.target.name == "self"
                            and stmt.target.name not in seen_fields
                        ):
                            param_hint = next(
                                (
                                    p.type_hint
                                    for p in fn.params
                                    if isinstance(stmt.value, Var) and p.name == stmt.value.name
                                ),
                                None,
                            )
                            fields.append(FieldDef(name=stmt.target.name, type_hint=param_hint))
                            seen_fields.add(stmt.target.name)
                else:
                    methods.append(fn)
            elif isinstance(item, ast.Pass):
                continue
            else:
                self._unsupported(item, f"class member {type(item).__name__}")

        return ClassDef(
            name=node.name,
            fields=fields,
            constructor=constructor,
            methods=methods,
            lineno=node.lineno,
            base=base_name,
        )

    def _convert_function(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_method: bool = False
    ) -> FuncDef:
        if node.decorator_list:
            allowed_decs = {"staticmethod", "classmethod", "property"}
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Name) and dec.id in allowed_decs):
                    self._unsupported(node, "function decorators")
        if node.args.posonlyargs or node.args.kwarg or node.args.kwonlyargs:
            self._unsupported(node, "keyword-only or **kwargs parameters")

        raw_args = list(node.args.args)
        if is_method and raw_args and raw_args[0].arg in ("self", "cls"):
            raw_args = raw_args[1:]

        defaults = list(node.args.defaults)
        default_offset = len(raw_args) - len(defaults)
        params: list[Param] = []
        for idx, arg in enumerate(raw_args):
            default_expr = (
                self._convert_expr(defaults[idx - default_offset])
                if idx >= default_offset
                else None
            )
            params.append(
                Param(
                    name=arg.arg,
                    type_hint=self._convert_type(arg.annotation),
                    default=default_expr,
                )
            )
        if node.args.vararg is not None:
            params.append(
                Param(
                    name=node.args.vararg.arg,
                    type_hint=self._convert_type(node.args.vararg.annotation),
                    is_rest=True,
                )
            )

        return_type = self._convert_type(node.returns)
        body = self._convert_block(node.body)
        return FuncDef(
            name=node.name,
            params=params,
            return_type=return_type,
            body=body,
            lineno=node.lineno,
            is_async=isinstance(node, ast.AsyncFunctionDef),
        )

    def _convert_block(self, stmts: list[ast.stmt]) -> list[Stmt]:
        out: list[Stmt] = []
        for s in stmts:
            out.extend(self._convert_stmt(s))
        return out

    def _convert_stmt(self, node: ast.stmt) -> list[Stmt]:
        # Docstring
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return []

        if isinstance(node, ast.Assign):
            return self._convert_assign(node)

        if isinstance(node, ast.AnnAssign):
            if not isinstance(node.target, ast.Name):
                self._unsupported(node, "annotated assignment to non-variable")
            if node.value is None:
                return [
                    VarDecl(
                        name=node.target.id,
                        value=None,
                        type_hint=self._convert_type(node.annotation),
                        lineno=node.lineno,
                    )
                ]
            if isinstance(node.value, ast.ListComp):
                return self._desugar_list_comp(
                    node.target.id, node.value, self._convert_type(node.annotation), node.lineno
                )
            return [
                VarDecl(
                    name=node.target.id,
                    value=self._convert_expr(node.value),
                    type_hint=self._convert_type(node.annotation),
                    lineno=node.lineno,
                )
            ]

        if isinstance(node, ast.AugAssign):
            target = self._convert_lvalue(node.target)
            op = self._binop_str(node.op, node)
            value = self._convert_expr(node.value)
            if op in ("**", "//", "&", "|", "^", "<<", ">>"):
                return [
                    Assign(
                        target=target,
                        value=BinOp(left=target, op=op, right=value, lineno=node.lineno),
                        lineno=node.lineno,
                    )
                ]
            return [AugAssign(target=target, op=op, value=value, lineno=node.lineno)]

        if isinstance(node, ast.Expr):
            if isinstance(node.value, ast.Call):
                call = node.value
                if isinstance(call.func, ast.Name) and call.func.id == "print":
                    if call.keywords:
                        self._unsupported(node, "print() keyword arguments")
                    return [
                        Print(
                            args=[self._convert_expr(a) for a in call.args],
                            lineno=node.lineno,
                        )
                    ]
            return [ExprStmt(expr=self._convert_expr(node.value), lineno=node.lineno)]

        if isinstance(node, ast.Return):
            if isinstance(node.value, ast.ListComp):
                tmp = self._next_temp("_comp")
                stmts = self._desugar_list_comp(tmp, node.value, None, node.lineno)
                stmts.append(Return(value=Var(tmp, lineno=node.lineno), lineno=node.lineno))
                return stmts
            val = self._convert_expr(node.value) if node.value is not None else None
            return [Return(value=val, lineno=node.lineno)]

        if isinstance(node, ast.If):
            return [self._convert_if(node)]

        if isinstance(node, ast.While):
            if node.orelse:
                self._unsupported(node, "while-else")
            return [
                While(
                    test=self._convert_expr(node.test),
                    body=self._convert_block(node.body),
                    lineno=node.lineno,
                )
            ]

        if isinstance(node, ast.For):
            if node.orelse:
                self._unsupported(node, "for-else")
            return [self._convert_for(node)]

        if isinstance(node, ast.Break):
            return [Break(lineno=node.lineno)]

        if isinstance(node, ast.Continue):
            return [Continue(lineno=node.lineno)]

        if isinstance(node, ast.Pass):
            return [Pass(lineno=node.lineno)]

        if isinstance(node, ast.Try):
            if node.orelse:
                self._unsupported(node, "try-else")
            err_var: str | None = None
            catch_body: list[Stmt] = []
            if len(node.handlers) == 1:
                h = node.handlers[0]
                err_var = h.name
                catch_body = self._convert_block(h.body)
            elif len(node.handlers) > 1:
                err_var = next((h.name for h in node.handlers if h.name), "err")
                elifs: list[tuple[Expr, list[Stmt]]] = []
                default_body: list[Stmt] = []
                first_if: tuple[Expr, list[Stmt]] | None = None
                for h in node.handlers:
                    h_body = self._convert_block(h.body)
                    if h.type is None or (isinstance(h.type, ast.Name) and h.type.id in ("Exception", "BaseException")):
                        default_body = h_body
                    else:
                        exc_name = h.type.id if isinstance(h.type, ast.Name) else "Exception"
                        cond = InstanceOf(Var(err_var, lineno=h.lineno), exc_name, lineno=h.lineno)
                        if first_if is None:
                            first_if = (cond, h_body)
                        else:
                            elifs.append((cond, h_body))
                if first_if is not None:
                    catch_body = [If(test=first_if[0], body=first_if[1], elifs=elifs, orelse=default_body, lineno=node.lineno)]
                else:
                    catch_body = default_body
            return [
                TryCatch(
                    try_body=self._convert_block(node.body),
                    err_var=err_var,
                    catch_body=catch_body,
                    finally_body=self._convert_block(node.finalbody),
                    lineno=node.lineno,
                )
            ]

        if isinstance(node, ast.Match):
            return [self._convert_match(node)]

        if isinstance(node, ast.With):
            if len(node.items) != 1:
                self._unsupported(node, "multi-item with statement")
            item = node.items[0]
            var_name = item.optional_vars.id if isinstance(item.optional_vars, ast.Name) else None
            return [
                WithStmt(
                    context=self._convert_expr(item.context_expr),
                    var=var_name,
                    body=self._convert_block(node.body),
                    lineno=node.lineno,
                )
            ]

        if isinstance(node, ast.Assert):
            return [
                AssertStmt(
                    test=self._convert_expr(node.test),
                    message=self._convert_expr(node.msg) if node.msg else None,
                    lineno=node.lineno,
                )
            ]

        if isinstance(node, ast.Delete):
            return [DeleteStmt(target=self._convert_lvalue(t), lineno=node.lineno) for t in node.targets]

        if isinstance(node, ast.Raise):
            msg: Expr = Literal("error", lineno=node.lineno)
            if node.exc is not None:
                if isinstance(node.exc, ast.Call) and node.exc.args:
                    msg = self._convert_expr(node.exc.args[0])
                else:
                    msg = self._convert_expr(node.exc)
            return [Throw(message=msg, lineno=node.lineno)]

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return [self._convert_function(node)]

        self._unsupported(node, type(node).__name__)
        return []

    def _convert_match(self, node: ast.Match) -> Switch:
        subject = self._convert_expr(node.subject)
        cases: list[tuple[list[Expr], list[Stmt]]] = []
        default: list[Stmt] = []
        for case in node.cases:
            body = self._convert_block(case.body)
            pat = case.pattern
            if isinstance(pat, ast.MatchAs) and pat.pattern is None and pat.name is None:
                default = body
            elif isinstance(pat, ast.MatchValue):
                cases.append(([self._convert_expr(pat.value)], body))
            elif isinstance(pat, ast.MatchSingleton):
                cases.append(([Literal(pat.value, lineno=node.lineno)], body))
            elif isinstance(pat, ast.MatchOr):
                vals: list[Expr] = []
                for p in pat.patterns:
                    if isinstance(p, ast.MatchValue):
                        vals.append(self._convert_expr(p.value))
                    elif isinstance(p, ast.MatchSingleton):
                        vals.append(Literal(p.value, lineno=node.lineno))
                    else:
                        self._unsupported(node, "complex match pattern")
                cases.append((vals, body))
            else:
                self._unsupported(node, f"match pattern {type(pat).__name__}")
        return Switch(subject=subject, cases=cases, default=default, lineno=node.lineno)

    def _convert_assign(self, node: ast.Assign) -> list[Stmt]:
        if len(node.targets) > 1:
            # Chained assignment: `a = b = expr` -> assign right-most first, then propagate
            val = self._convert_expr(node.value)
            stmts: list[Stmt] = []
            last_target = self._convert_lvalue(node.targets[-1])
            stmts.append(Assign(target=last_target, value=val, lineno=node.lineno))
            for t in reversed(node.targets[:-1]):
                stmts.append(Assign(target=self._convert_lvalue(t), value=last_target, lineno=node.lineno))
            return stmts
        target = node.targets[0]

        # Tuple unpacking: a, b = expr1, expr2 (supports swaps like a, b = b, a!)
        if isinstance(target, (ast.Tuple, ast.List)):
            if isinstance(node.value, (ast.Tuple, ast.List)) and len(target.elts) == len(node.value.elts):
                lhs_names = {e.id for e in target.elts if isinstance(e, ast.Name)}
                rhs_names = {
                    n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)
                }
                if lhs_names & rhs_names:
                    stmts = []
                    tmps: list[str] = []
                    for rhs_elt in node.value.elts:
                        t = self._next_temp("_swap")
                        tmps.append(t)
                        stmts.append(Assign(target=Var(t, lineno=node.lineno), value=self._convert_expr(rhs_elt), lineno=node.lineno))
                    for lhs_elt, t in zip(target.elts, tmps):
                        stmts.append(Assign(target=self._convert_lvalue(lhs_elt), value=Var(t, lineno=node.lineno), lineno=node.lineno))
                    return stmts
                return [
                    Assign(
                        target=self._convert_lvalue(lhs_elt),
                        value=self._convert_expr(rhs_elt),
                        lineno=node.lineno,
                    )
                    for lhs_elt, rhs_elt in zip(target.elts, node.value.elts)
                ]
            tmp = self._next_temp("_unpack")
            stmts = [Assign(target=Var(tmp, lineno=node.lineno), value=self._convert_expr(node.value), lineno=node.lineno)]
            for idx, lhs_elt in enumerate(target.elts):
                stmts.append(
                    Assign(
                        target=self._convert_lvalue(lhs_elt),
                        value=Index(target=Var(tmp, lineno=node.lineno), index=Literal(idx, lineno=node.lineno), lineno=node.lineno),
                        lineno=node.lineno,
                    )
                )
            return stmts

        if isinstance(target, ast.Name) and isinstance(node.value, ast.ListComp):
            return self._desugar_list_comp(target.id, node.value, None, node.lineno)
        if isinstance(target, ast.Name) and isinstance(node.value, ast.DictComp):
            return self._desugar_dict_comp(target.id, node.value, node.lineno)
        if isinstance(target, ast.Name) and isinstance(node.value, ast.Call) and len(node.value.args) == 1 and isinstance(node.value.args[0], ast.GeneratorExp):
            return self._desugar_gen_call(target.id, node.value, node.lineno)

        return [
            Assign(
                target=self._convert_lvalue(target),
                value=self._convert_expr(node.value),
                lineno=node.lineno,
            )
        ]

    def _desugar_dict_comp(self, target_name: str, comp: ast.DictComp, lineno: int) -> list[Stmt]:
        if len(comp.generators) != 1:
            self._unsupported(comp, "multi-generator dict comprehensions")
        gen = comp.generators[0]
        k_expr = self._convert_expr(comp.key)
        v_expr = self._convert_expr(comp.value)
        set_stmt: Stmt = Assign(
            target=Index(Var(target_name, lineno=lineno), k_expr, lineno=lineno),
            value=v_expr,
            lineno=lineno,
        )
        body: list[Stmt] = [set_stmt]
        if gen.ifs:
            cond = (
                self._convert_expr(gen.ifs[0])
                if len(gen.ifs) == 1
                else BoolOp("and", [self._convert_expr(c) for c in gen.ifs], lineno=lineno)
            )
            body = [If(test=cond, body=body, lineno=lineno)]
        init_stmt = Assign(target=Var(target_name, lineno=lineno), value=MapLit([], lineno=lineno), lineno=lineno)
        loop = self._build_for_target(gen.target, gen.iter, body, lineno)
        return [init_stmt, loop]

    def _desugar_gen_call(self, target_name: str, call: ast.Call, lineno: int) -> list[Stmt]:
        gen_exp = call.args[0]
        assert isinstance(gen_exp, ast.GeneratorExp)
        fn_name = call.func.id if isinstance(call.func, ast.Name) else ""
        if len(gen_exp.generators) != 1:
            self._unsupported(gen_exp, "multi-generator expression")
        gen = gen_exp.generators[0]
        elt = self._convert_expr(gen_exp.elt)
        if fn_name == "sum":
            init_stmt: Stmt = Assign(target=Var(target_name, lineno=lineno), value=Literal(0, lineno=lineno), lineno=lineno)
            step_stmt: Stmt = AugAssign(target=Var(target_name, lineno=lineno), op="+", value=elt, lineno=lineno)
        elif fn_name == "any":
            init_stmt = Assign(target=Var(target_name, lineno=lineno), value=Literal(False, lineno=lineno), lineno=lineno)
            step_stmt = If(test=elt, body=[Assign(Var(target_name, lineno=lineno), Literal(True, lineno=lineno), lineno=lineno), Break(lineno=lineno)], lineno=lineno)
        elif fn_name == "all":
            init_stmt = Assign(target=Var(target_name, lineno=lineno), value=Literal(True, lineno=lineno), lineno=lineno)
            step_stmt = If(test=UnaryOp("not", elt, lineno=lineno), body=[Assign(Var(target_name, lineno=lineno), Literal(False, lineno=lineno), lineno=lineno), Break(lineno=lineno)], lineno=lineno)
        else:
            tmp = self._next_temp("_gen")
            lc = ast.ListComp(elt=gen_exp.elt, generators=gen_exp.generators)
            stmts = self._desugar_list_comp(tmp, lc, None, lineno)
            stmts.append(Assign(target=Var(target_name, lineno=lineno), value=Call(fn_name, [Var(tmp, lineno=lineno)], lineno=lineno), lineno=lineno))
            return stmts
        body: list[Stmt] = [step_stmt]
        if gen.ifs:
            cond = (
                self._convert_expr(gen.ifs[0])
                if len(gen.ifs) == 1
                else BoolOp("and", [self._convert_expr(c) for c in gen.ifs], lineno=lineno)
            )
            body = [If(test=cond, body=body, lineno=lineno)]
        loop = self._build_for_target(gen.target, gen.iter, body, lineno)
        return [init_stmt, loop]

    def _desugar_list_comp(
        self, target_name: str, comp: ast.ListComp, type_hint: IRType | None, lineno: int
    ) -> list[Stmt]:
        if len(comp.generators) != 1:
            self._unsupported(comp, "multi-generator list comprehensions")
        gen = comp.generators[0]
        if not isinstance(gen.target, ast.Name):
            self._unsupported(comp, "complex list comprehension target")
        elt_expr = self._convert_expr(comp.elt)
        push_stmt: Stmt = ExprStmt(
            expr=MethodCall(
                target=Var(target_name, lineno=lineno),
                method="push",
                args=[elt_expr],
                lineno=lineno,
            ),
            lineno=lineno,
        )
        body: list[Stmt] = [push_stmt]
        if gen.ifs:
            cond = (
                self._convert_expr(gen.ifs[0])
                if len(gen.ifs) == 1
                else BoolOp("and", [self._convert_expr(c) for c in gen.ifs], lineno=lineno)
            )
            body = [If(test=cond, body=body, lineno=lineno)]

        init_stmt: Stmt = (
            VarDecl(name=target_name, value=ListLit([], lineno=lineno), type_hint=type_hint, lineno=lineno)
            if type_hint
            else Assign(target=Var(target_name, lineno=lineno), value=ListLit([], lineno=lineno), lineno=lineno)
        )
        loop = self._build_for(gen.target.id, gen.iter, body, lineno)
        return [init_stmt, loop]

    def _convert_lvalue(self, node: ast.expr) -> Expr:
        if isinstance(node, ast.Name):
            return Var(node.id, lineno=node.lineno)
        if isinstance(node, ast.Subscript):
            if isinstance(node.slice, ast.Slice):
                self._unsupported(node, "slice assignment")
            return Index(
                target=self._convert_expr(node.value),
                index=self._convert_expr(node.slice),
                lineno=node.lineno,
            )
        if isinstance(node, ast.Attribute):
            return Attr(
                target=self._convert_expr(node.value),
                name=node.attr,
                lineno=node.lineno,
            )
        self._unsupported(node, f"assignment target {type(node).__name__}")
        return Var("")

    def _convert_if(self, node: ast.If) -> If:
        test = self._convert_expr(node.test)
        body = self._convert_block(node.body)
        elifs: list[tuple[Expr, list[Stmt]]] = []
        cur_else = node.orelse
        while len(cur_else) == 1 and isinstance(cur_else[0], ast.If):
            sub = cur_else[0]
            elifs.append((self._convert_expr(sub.test), self._convert_block(sub.body)))
            cur_else = sub.orelse
        orelse = self._convert_block(cur_else)
        return If(test=test, body=body, elifs=elifs, orelse=orelse, lineno=node.lineno)

    def _convert_for(self, node: ast.For) -> Stmt:
        body = self._convert_block(node.body)
        return self._build_for_target(node.target, node.iter, body, node.lineno)

    def _build_for_target(
        self, target_node: ast.expr, iter_node: ast.expr, body: list[Stmt], lineno: int
    ) -> Stmt:
        if isinstance(target_node, ast.Name):
            return self._build_for(target_node.id, iter_node, body, lineno)
        if isinstance(target_node, (ast.Tuple, ast.List)) and len(target_node.elts) == 2 and all(isinstance(e, ast.Name) for e in target_node.elts):
            v1, v2 = target_node.elts[0].id, target_node.elts[1].id  # type: ignore[union-attr]
            # `for i, x in enumerate(arr):`
            if (
                isinstance(iter_node, ast.Call)
                and isinstance(iter_node.func, ast.Name)
                and iter_node.func.id == "enumerate"
                and len(iter_node.args) == 1
            ):
                arr_expr = self._convert_expr(iter_node.args[0])
                elem_bind = Assign(target=Var(v2, lineno=lineno), value=Index(arr_expr, Var(v1, lineno=lineno), lineno=lineno), lineno=lineno)
                return ForRange(
                    var=v1,
                    start=Literal(0, lineno=lineno),
                    stop=Call("len", [arr_expr], lineno=lineno),
                    body=[elem_bind, *body],
                    lineno=lineno,
                )
            # `for a, b in zip(xs, ys):`
            if (
                isinstance(iter_node, ast.Call)
                and isinstance(iter_node.func, ast.Name)
                and iter_node.func.id == "zip"
                and len(iter_node.args) == 2
            ):
                xs = self._convert_expr(iter_node.args[0])
                ys = self._convert_expr(iter_node.args[1])
                idx_var = self._next_temp("_zi")
                b1 = Assign(target=Var(v1, lineno=lineno), value=Index(xs, Var(idx_var, lineno=lineno), lineno=lineno), lineno=lineno)
                b2 = Assign(target=Var(v2, lineno=lineno), value=Index(ys, Var(idx_var, lineno=lineno), lineno=lineno), lineno=lineno)
                return ForRange(
                    var=idx_var,
                    start=Literal(0, lineno=lineno),
                    stop=Call("min", [Call("len", [xs], lineno=lineno), Call("len", [ys], lineno=lineno)], lineno=lineno),
                    body=[b1, b2, *body],
                    lineno=lineno,
                )
            # `for k, v in d.items():`
            if (
                isinstance(iter_node, ast.Call)
                and isinstance(iter_node.func, ast.Attribute)
                and iter_node.func.attr == "items"
                and not iter_node.args
            ):
                d_expr = self._convert_expr(iter_node.func.value)
                v_bind = Assign(target=Var(v2, lineno=lineno), value=Index(d_expr, Var(v1, lineno=lineno), lineno=lineno), lineno=lineno)
                return ForEach(var=v1, iterable=d_expr, body=[v_bind, *body], is_keys=True, lineno=lineno)
        self._unsupported(target_node, "for-loop unpacking target")
        return Pass(lineno=lineno)

    def _build_for(self, var: str, iter_node: ast.expr, body: list[Stmt], lineno: int) -> Stmt:
        if (
            isinstance(iter_node, ast.Call)
            and isinstance(iter_node.func, ast.Name)
            and iter_node.func.id == "range"
            and not iter_node.keywords
        ):
            args = iter_node.args
            if len(args) == 1:
                return ForRange(
                    var=var,
                    start=Literal(0, lineno=lineno),
                    stop=self._convert_expr(args[0]),
                    step=None,
                    body=body,
                    lineno=lineno,
                )
            if len(args) == 2:
                return ForRange(
                    var=var,
                    start=self._convert_expr(args[0]),
                    stop=self._convert_expr(args[1]),
                    step=None,
                    body=body,
                    lineno=lineno,
                )
            if len(args) == 3:
                return ForRange(
                    var=var,
                    start=self._convert_expr(args[0]),
                    stop=self._convert_expr(args[1]),
                    step=self._convert_expr(args[2]),
                    body=body,
                    lineno=lineno,
                )
            self._unsupported(iter_node, "range() with invalid argument count")

        return ForEach(
            var=var,
            iterable=self._convert_expr(iter_node),
            body=body,
            lineno=lineno,
        )

    def _convert_expr(self, node: ast.expr) -> Expr:
        lineno = getattr(node, "lineno", 0)
        if isinstance(node, ast.Constant):
            if node.value is None or isinstance(node.value, (bool, int, float, str)):
                return Literal(node.value, lineno=lineno)
            self._unsupported(node, f"constant of type {type(node.value).__name__}")

        if isinstance(node, ast.Name):
            if node.id == "True":
                return Literal(True, lineno=lineno)
            if node.id == "False":
                return Literal(False, lineno=lineno)
            if node.id == "None":
                return Literal(None, lineno=lineno)
            return Var(node.id, lineno=lineno)

        if isinstance(node, ast.JoinedStr):
            parts: list[Expr] = []
            for v in node.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(Literal(v.value, lineno=lineno))
                elif isinstance(v, ast.FormattedValue):
                    parts.append(self._convert_expr(v.value))
                else:
                    self._unsupported(v, "complex f-string part")
            return InterpolatedString(parts=parts, lineno=lineno)

        if isinstance(node, (ast.List, ast.Tuple)):
            return ListLit(
                elements=[self._convert_expr(e) for e in node.elts],
                lineno=lineno,
            )

        if isinstance(node, ast.Set):
            return SetLit(
                elements=[self._convert_expr(e) for e in node.elts],
                lineno=lineno,
            )

        if isinstance(node, ast.Dict):
            entries: list[tuple[Expr, Expr]] = []
            for k, v in zip(node.keys, node.values):
                if k is None:
                    self._unsupported(node, "dict unpacking (**d)")
                entries.append((self._convert_expr(k), self._convert_expr(v)))
            return MapLit(entries=entries, lineno=lineno)

        if isinstance(node, ast.BinOp):
            return BinOp(
                left=self._convert_expr(node.left),
                op=self._binop_str(node.op, node),
                right=self._convert_expr(node.right),
                lineno=lineno,
            )

        if isinstance(node, ast.UnaryOp):
            op_map = {
                ast.UAdd: "+",
                ast.USub: "-",
                ast.Not: "not",
                ast.Invert: "~",
            }
            op = op_map.get(type(node.op))
            if op is None:
                self._unsupported(node, f"unary operator {type(node.op).__name__}")
            return UnaryOp(op=op, operand=self._convert_expr(node.operand), lineno=lineno)

        if isinstance(node, ast.BoolOp):
            op = "and" if isinstance(node.op, ast.And) else "or"
            return BoolOp(
                op=op,
                values=[self._convert_expr(v) for v in node.values],
                lineno=lineno,
            )

        if isinstance(node, ast.Compare):
            return self._convert_compare(node)

        if isinstance(node, ast.IfExp):
            return Ternary(
                test=self._convert_expr(node.test),
                if_true=self._convert_expr(node.body),
                if_false=self._convert_expr(node.orelse),
                lineno=lineno,
            )

        if isinstance(node, ast.Subscript):
            target = self._convert_expr(node.value)
            if isinstance(node.slice, ast.Slice):
                if node.slice.step is not None:
                    self._unsupported(node, "slice with step")
                return Slice(
                    target=target,
                    start=self._convert_expr(node.slice.lower) if node.slice.lower else None,
                    stop=self._convert_expr(node.slice.upper) if node.slice.upper else None,
                    lineno=lineno,
                )
            return Index(
                target=target,
                index=self._convert_expr(node.slice),
                lineno=lineno,
            )

        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "math":
                if node.attr == "pi":
                    return Literal(3.141592653589793, lineno=lineno)
                if node.attr == "e":
                    return Literal(2.718281828459045, lineno=lineno)
            return Attr(target=self._convert_expr(node.value), name=node.attr, lineno=lineno)

        if isinstance(node, ast.Call):
            return self._convert_call(node)

        if isinstance(node, ast.Await):
            return Await(expr=self._convert_expr(node.value), lineno=lineno)

        if isinstance(node, ast.Lambda):
            params = [Param(name=a.arg) for a in node.args.args]
            return Lambda(
                params=params,
                expr_body=self._convert_expr(node.body),
                lineno=lineno,
            )

        self._unsupported(node, type(node).__name__)
        return Literal(None)

    def _convert_compare(self, node: ast.Compare) -> Expr:
        op_map = {
            ast.Eq: "==",
            ast.NotEq: "!=",
            ast.Lt: "<",
            ast.LtE: "<=",
            ast.Gt: ">",
            ast.GtE: ">=",
            ast.Is: "==",
            ast.IsNot: "!=",
            ast.In: "in",
            ast.NotIn: "not in",
        }
        parts: list[Expr] = []
        left = self._convert_expr(node.left)
        for op_node, comp_node in zip(node.ops, node.comparators):
            op = op_map.get(type(op_node))
            if op is None:
                self._unsupported(node, f"comparison operator {type(op_node).__name__}")
            right = self._convert_expr(comp_node)
            parts.append(Compare(left=left, op=op, right=right, lineno=node.lineno))
            left = right
        if len(parts) == 1:
            return parts[0]
        return BoolOp(op="and", values=parts, lineno=node.lineno)

    def _convert_call(self, node: ast.Call) -> Expr:
        lineno = node.lineno
        if node.keywords:
            self._unsupported(node, "keyword arguments")
        args = [self._convert_expr(a) for a in node.args]

        if isinstance(node.func, ast.Name):
            name = node.func.id
            if name == "print":
                self._unsupported(node, "print() used as an expression")
            if name == "isinstance" and len(args) == 2 and isinstance(node.args[1], ast.Name):
                return InstanceOf(operand=args[0], class_name=node.args[1].id, lineno=lineno)
            if name == "type" and len(args) == 1:
                return TypeOf(operand=args[0], lineno=lineno)
            if name in self._class_names:
                return NewObj(class_name=name, args=args, lineno=lineno)
            return Call(func=name, args=args, lineno=lineno)

        if isinstance(node.func, ast.Attribute):
            # super().__init__(...) / super().method(...)
            if (
                isinstance(node.func.value, ast.Call)
                and isinstance(node.func.value.func, ast.Name)
                and node.func.value.func.id == "super"
            ):
                method_name = None if node.func.attr == "__init__" else node.func.attr
                return SuperCall(method=method_name, args=args, lineno=lineno)
            # math.sqrt(x), math.floor(x), etc.
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "math":
                mapped = _MATH_FUNCS.get(node.func.attr)
                if mapped:
                    return Call(func=mapped, args=args, lineno=lineno)
            target = self._convert_expr(node.func.value)
            if node.func.attr == "get" and len(args) in (1, 2):
                default_val = args[1] if len(args) == 2 else Literal(None, lineno=lineno)
                return MethodCall(target=target, method="get_or_default", args=[args[0], default_val], lineno=lineno)
            method = _METHOD_ALIASES.get(node.func.attr, node.func.attr)
            return MethodCall(target=target, method=method, args=args, lineno=lineno)

        self._unsupported(node, "dynamic function calls")
        return Literal(None)

    def _binop_str(self, op: ast.operator, node: ast.AST) -> str:
        mapping = {
            ast.Add: "+",
            ast.Sub: "-",
            ast.Mult: "*",
            ast.Div: "/",
            ast.FloorDiv: "//",
            ast.Mod: "%",
            ast.Pow: "**",
            ast.BitAnd: "&",
            ast.BitOr: "|",
            ast.BitXor: "^",
            ast.LShift: "<<",
            ast.RShift: ">>",
        }
        result = mapping.get(type(op))
        if result is None:
            self._unsupported(node, f"operator {type(op).__name__}")
        return result

    @staticmethod
    def _unsupported(node: ast.AST, feature: str) -> None:
        line = getattr(node, "lineno", None)
        location = f" at line {line}" if line else ""
        raise ConversionError(f"Unsupported Python syntax{location}: {feature}")
