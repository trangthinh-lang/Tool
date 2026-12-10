"""Typed Intermediate Representation (IR) for multi-language transpilation."""

from __future__ import annotations

from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Type System
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class IRType:
    """Base class for inferred or annotated types."""


@dataclass(frozen=True)
class PrimitiveType(IRType):
    name: str  # "int", "float", "string", "bool", "void", "null", "unknown"


@dataclass(frozen=True)
class ListType(IRType):
    element: IRType


@dataclass(frozen=True)
class MapType(IRType):
    key: IRType
    value: IRType


@dataclass(frozen=True)
class ClassType(IRType):
    name: str


INT_TYPE = PrimitiveType("int")
FLOAT_TYPE = PrimitiveType("float")
STRING_TYPE = PrimitiveType("string")
BOOL_TYPE = PrimitiveType("bool")
VOID_TYPE = PrimitiveType("void")
NULL_TYPE = PrimitiveType("null")
UNKNOWN_TYPE = PrimitiveType("unknown")


def is_numeric(t: IRType) -> bool:
    return t in (INT_TYPE, FLOAT_TYPE)


def is_unknown(t: IRType) -> bool:
    if t == UNKNOWN_TYPE:
        return True
    if isinstance(t, ListType):
        return is_unknown(t.element)
    if isinstance(t, MapType):
        return is_unknown(t.key) or is_unknown(t.value)
    return False


def merge_types(a: IRType, b: IRType) -> IRType:
    """Merge two types when both are observed in the same slot."""
    if a == UNKNOWN_TYPE:
        return b
    if b == UNKNOWN_TYPE:
        return a
    if a == b:
        return a
    if {a, b} == {INT_TYPE, FLOAT_TYPE}:
        return FLOAT_TYPE
    if isinstance(a, ListType) and isinstance(b, ListType):
        return ListType(merge_types(a.element, b.element))
    if isinstance(a, MapType) and isinstance(b, MapType):
        return MapType(merge_types(a.key, b.key), merge_types(a.value, b.value))
    return UNKNOWN_TYPE


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------


@dataclass
class Expr:
    lineno: int = field(default=0, kw_only=True)


@dataclass
class Literal(Expr):
    value: int | float | str | bool | None = None


@dataclass
class Var(Expr):
    name: str = ""


@dataclass
class ListLit(Expr):
    elements: list[Expr] = field(default_factory=list)


@dataclass
class SetLit(Expr):
    elements: list[Expr] = field(default_factory=list)


@dataclass
class MapLit(Expr):
    entries: list[tuple[Expr, Expr]] = field(default_factory=list)


@dataclass
class BinOp(Expr):
    left: Expr = field(default_factory=Literal)
    op: str = "+"  # +, -, *, /, //, %, **, &, |, ^, <<, >>
    right: Expr = field(default_factory=Literal)


@dataclass
class UnaryOp(Expr):
    op: str = "-"  # +, -, not, ~
    operand: Expr = field(default_factory=Literal)


@dataclass
class BoolOp(Expr):
    op: str = "and"  # "and", "or"
    values: list[Expr] = field(default_factory=list)


@dataclass
class Compare(Expr):
    left: Expr = field(default_factory=Literal)
    op: str = "=="  # ==, !=, <, <=, >, >=, in, not in
    right: Expr = field(default_factory=Literal)


@dataclass
class Ternary(Expr):
    test: Expr = field(default_factory=Literal)
    if_true: Expr = field(default_factory=Literal)
    if_false: Expr = field(default_factory=Literal)


@dataclass
class Index(Expr):
    target: Expr = field(default_factory=Literal)
    index: Expr = field(default_factory=Literal)


@dataclass
class Slice(Expr):
    target: Expr = field(default_factory=Literal)
    start: Expr | None = None
    stop: Expr | None = None


@dataclass
class Attr(Expr):
    target: Expr = field(default_factory=Literal)
    name: str = ""


@dataclass
class Call(Expr):
    func: str = ""
    args: list[Expr] = field(default_factory=list)


@dataclass
class MethodCall(Expr):
    target: Expr = field(default_factory=Literal)
    method: str = ""
    args: list[Expr] = field(default_factory=list)


@dataclass
class NewObj(Expr):
    class_name: str = ""
    args: list[Expr] = field(default_factory=list)


@dataclass
class InterpolatedString(Expr):
    parts: list[Expr] = field(default_factory=list)


@dataclass
class RegexLit(Expr):
    pattern: str = ""
    flags: str = ""


@dataclass
class Await(Expr):
    expr: Expr = field(default_factory=Literal)


@dataclass
class Spread(Expr):
    expr: Expr = field(default_factory=Literal)


@dataclass
class Lambda(Expr):
    params: list[Param] = field(default_factory=list)
    body: list[Stmt] = field(default_factory=list)
    expr_body: Expr | None = None
    is_async: bool = False


@dataclass
class TypeOf(Expr):
    operand: Expr = field(default_factory=Literal)


@dataclass
class InstanceOf(Expr):
    operand: Expr = field(default_factory=Literal)
    class_name: str = ""


@dataclass
class NullishCoalesce(Expr):
    left: Expr = field(default_factory=Literal)
    right: Expr = field(default_factory=Literal)


@dataclass
class SuperCall(Expr):
    method: str | None = None  # None means super(...) constructor
    args: list[Expr] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Statements & Declarations
# ---------------------------------------------------------------------------


@dataclass
class Stmt:
    lineno: int = field(default=0, kw_only=True)


@dataclass
class ImportStmt(Stmt):
    module: str = ""
    alias: str | None = None
    names: list[tuple[str, str | None]] = field(default_factory=list)


@dataclass
class DestructureObj(Stmt):
    # Each entry: (source_key, local_name, default_expr | None)
    bindings: list[tuple[str, str, Expr | None]] = field(default_factory=list)
    value: Expr = field(default_factory=Literal)
    is_const: bool = False


@dataclass
class DestructureList(Stmt):
    names: list[str] = field(default_factory=list)
    value: Expr = field(default_factory=Literal)
    is_const: bool = False


@dataclass
class VarDecl(Stmt):
    name: str = ""
    value: Expr | None = None
    type_hint: IRType | None = None
    is_const: bool = False


@dataclass
class Assign(Stmt):
    target: Expr = field(default_factory=Var)
    value: Expr = field(default_factory=Literal)


@dataclass
class AugAssign(Stmt):
    target: Expr = field(default_factory=Var)
    op: str = "+"  # +, -, *, /, //, %
    value: Expr = field(default_factory=Literal)


@dataclass
class Print(Stmt):
    args: list[Expr] = field(default_factory=list)


@dataclass
class ReadInput(Stmt):
    targets: list[Expr] = field(default_factory=list)


@dataclass
class Return(Stmt):
    value: Expr | None = None


@dataclass
class ExprStmt(Stmt):
    expr: Expr = field(default_factory=Literal)


@dataclass
class If(Stmt):
    test: Expr = field(default_factory=Literal)
    body: list[Stmt] = field(default_factory=list)
    elifs: list[tuple[Expr, list[Stmt]]] = field(default_factory=list)
    orelse: list[Stmt] = field(default_factory=list)


@dataclass
class While(Stmt):
    test: Expr = field(default_factory=Literal)
    body: list[Stmt] = field(default_factory=list)


@dataclass
class DoWhile(Stmt):
    body: list[Stmt] = field(default_factory=list)
    test: Expr = field(default_factory=Literal)


@dataclass
class Switch(Stmt):
    subject: Expr = field(default_factory=Literal)
    cases: list[tuple[list[Expr], list[Stmt]]] = field(default_factory=list)
    default: list[Stmt] = field(default_factory=list)


@dataclass
class WithStmt(Stmt):
    context: Expr = field(default_factory=Literal)
    var: str | None = None
    body: list[Stmt] = field(default_factory=list)


@dataclass
class AssertStmt(Stmt):
    test: Expr = field(default_factory=Literal)
    message: Expr | None = None


@dataclass
class DeleteStmt(Stmt):
    target: Expr = field(default_factory=Literal)


@dataclass
class EnumDef(Stmt):
    name: str = ""
    members: list[tuple[str, Expr | None]] = field(default_factory=list)


@dataclass
class ForRange(Stmt):
    var: str = ""
    start: Expr = field(default_factory=lambda: Literal(0))
    stop: Expr = field(default_factory=lambda: Literal(0))
    step: Expr | None = None
    inclusive: bool = False
    body: list[Stmt] = field(default_factory=list)


@dataclass
class ForEach(Stmt):
    var: str = ""
    iterable: Expr = field(default_factory=Literal)
    body: list[Stmt] = field(default_factory=list)
    index_var: str | None = None  # e.g. `for i, x in enumerate(arr)` or `for k, v in d.items()`
    is_keys: bool = False  # JS `for (const k in obj)`


@dataclass
class ForCStyle(Stmt):
    init: Stmt | None = None
    cond: Expr | None = None
    update: Stmt | None = None
    body: list[Stmt] = field(default_factory=list)


@dataclass
class Break(Stmt):
    pass


@dataclass
class Continue(Stmt):
    pass


@dataclass
class Pass(Stmt):
    pass


@dataclass
class TryCatch(Stmt):
    try_body: list[Stmt] = field(default_factory=list)
    err_var: str | None = None
    catch_body: list[Stmt] = field(default_factory=list)
    finally_body: list[Stmt] = field(default_factory=list)


@dataclass
class Throw(Stmt):
    message: Expr = field(default_factory=lambda: Literal("error"))


@dataclass
class Param:
    name: str
    type_hint: IRType | None = None
    default: Expr | None = None
    is_rest: bool = False


@dataclass
class FuncDef(Stmt):
    name: str = ""
    params: list[Param] = field(default_factory=list)
    return_type: IRType | None = None
    body: list[Stmt] = field(default_factory=list)
    is_async: bool = False


@dataclass
class FieldDef:
    name: str
    type_hint: IRType | None = None
    default: Expr | None = None


@dataclass
class ClassDef:
    name: str
    fields: list[FieldDef] = field(default_factory=list)
    constructor: FuncDef | None = None
    methods: list[FuncDef] = field(default_factory=list)
    lineno: int = 0
    base: str | None = None


@dataclass
class Program:
    classes: list[ClassDef] = field(default_factory=list)
    enums: list[EnumDef] = field(default_factory=list)
    functions: list[FuncDef] = field(default_factory=list)
    statements: list[Stmt] = field(default_factory=list)
