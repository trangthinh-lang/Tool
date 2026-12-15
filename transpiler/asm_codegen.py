"""Deterministic Many-to-N Assembly Code Generator from Analyzed IR.

Supports N target Assembly ISAs from a single shared IR produced by any of the
10 source-language frontends (Python, JS, TS, Java, C#, Go, C++, Rust, PHP, Kotlin):
  - asm_mips   : MIPS32 Assembly (O32 ABI, MARS / QtSPIM syscalls)
  - asm_x86_64 : x86-64 Intel / NASM syntax (System V AMD64 ABI)
  - asm_arm64  : ARM64 / AArch64 GNU GAS syntax (AAPCS64 ABI)
  - asm_riscv64: RISC-V 64-bit RV64IM GNU GAS syntax (LP64 ABI)
  - asm_x86    : x86 32-bit Intel / NASM syntax (cdecl ABI)
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any

from transpiler.analyzer import AnalysisResult
from transpiler.errors import ASSEMBLY_TARGETS, ConversionError, SOURCE_LANGUAGES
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
)


@dataclass(frozen=True)
class _ISAConfig:
    key: str
    display_name: str
    arch_label: str
    abi_label: str
    syntax_label: str
    comment_prefix: str
    word_size: int
    int_fmt: str
    arg_regs: tuple[str, ...]
    build_hint: str


_ISA_CONFIGS: dict[str, _ISAConfig] = {
    "asm_mips": _ISAConfig(
        key="asm_mips",
        display_name=ASSEMBLY_TARGETS["asm_mips"],
        arch_label="MIPS32 (32-bit)",
        abi_label="MIPS O32 ABI (MARS / QtSPIM syscalls)",
        syntax_label="MIPS32 Assembly",
        comment_prefix="#",
        word_size=4,
        int_fmt="%d",
        arg_regs=("$a0", "$a1", "$a2", "$a3"),
        build_hint="Run directly in MARS 4.5 / QtSPIM (or assemble with mips-linux-gnu-as)",
    ),
    "asm_x86_64": _ISAConfig(
        key="asm_x86_64",
        display_name=ASSEMBLY_TARGETS["asm_x86_64"],
        arch_label="x86-64 (64-bit)",
        abi_label="System V AMD64 ABI",
        syntax_label="NASM Intel syntax",
        comment_prefix=";",
        word_size=8,
        int_fmt="%ld",
        arg_regs=("rdi", "rsi", "rdx", "rcx", "r8", "r9"),
        build_hint="nasm -f elf64 out.asm -o out.o && gcc -no-pie out.o -o out",
    ),
    "asm_arm64": _ISAConfig(
        key="asm_arm64",
        display_name=ASSEMBLY_TARGETS["asm_arm64"],
        arch_label="ARM64 / AArch64 (64-bit)",
        abi_label="AAPCS64 ABI",
        syntax_label="GNU AArch64 GAS syntax",
        comment_prefix="//",
        word_size=8,
        int_fmt="%ld",
        arg_regs=("x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7"),
        build_hint="aarch64-linux-gnu-gcc out.s -o out",
    ),
    "asm_riscv64": _ISAConfig(
        key="asm_riscv64",
        display_name=ASSEMBLY_TARGETS["asm_riscv64"],
        arch_label="RISC-V 64-bit (RV64IM)",
        abi_label="RISC-V LP64 ABI",
        syntax_label="GNU RISC-V GAS syntax",
        comment_prefix="#",
        word_size=8,
        int_fmt="%ld",
        arg_regs=("a0", "a1", "a2", "a3", "a4", "a5", "a6", "a7"),
        build_hint="riscv64-linux-gnu-gcc out.s -o out",
    ),
    "asm_x86": _ISAConfig(
        key="asm_x86",
        display_name=ASSEMBLY_TARGETS["asm_x86"],
        arch_label="x86 (32-bit IA-32)",
        abi_label="cdecl ABI",
        syntax_label="NASM 32-bit Intel syntax",
        comment_prefix=";",
        word_size=4,
        int_fmt="%d",
        arg_regs=(),
        build_hint="nasm -f elf32 out.asm -o out.o && gcc -m32 -no-pie out.o -o out",
    ),
}

_IDENT_RE = re.compile(r"[^A-Za-z0-9_]")


def _sanitize_symbol(name: str) -> str:
    cleaned = _IDENT_RE.sub("_", str(name or "sym"))
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"sym_{cleaned}"
    return cleaned


def _nasm_string_bytes(text: str) -> str:
    """Format a Python string as NASM `db` literal operands with null terminator."""
    parts: list[str] = []
    chunk: list[str] = []

    def _flush() -> None:
        if chunk:
            parts.append('"' + "".join(chunk) + '"')
            chunk.clear()

    for ch in text:
        code = ord(ch)
        if ch == '"':
            _flush()
            parts.append("34")
        elif ch == "\\":
            _flush()
            parts.append("92")
        elif 32 <= code <= 126:
            chunk.append(ch)
        else:
            _flush()
            for byte in ch.encode("utf-8"):
                parts.append(str(byte))
    _flush()
    parts.append("0")
    return ", ".join(parts)


def _gas_escape(text: str) -> str:
    """Format a Python string for GNU AS `.asciz` directive."""
    out: list[str] = []
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 32:
            out.append(f"\\{ord(ch):03o}")
        else:
            out.append(ch)
    return "".join(out)


class _FrameLayout:
    """Tracks stack-allocated local variables and temporaries for one function."""

    def __init__(self, word_size: int) -> None:
        self.word_size = word_size
        self.slots: dict[str, int] = {}
        self.var_types: dict[str, IRType] = {}
        self.array_lengths: dict[str, int] = {}
        self.next_offset = word_size  # grows away from fp (positive distance)

    def ensure_slot(self, name: str, ir_type: IRType = UNKNOWN_TYPE) -> int:
        if name not in self.slots:
            self.slots[name] = self.next_offset
            self.next_offset += self.word_size
        if ir_type != UNKNOWN_TYPE:
            self.var_types[name] = ir_type
        return self.slots[name]

    def alloc_array(self, name: str, count: int) -> int:
        """Reserve contiguous stack space for `count` words + return base offset."""
        size_words = max(1, count)
        self.next_offset += size_words * self.word_size
        base_offset = self.next_offset - self.word_size
        self.slots[name] = base_offset
        self.array_lengths[name] = count
        return base_offset

    def alloc_temp(self, tag: str = "tmp") -> int:
        offset = self.next_offset
        self.next_offset += self.word_size
        return offset

    @property
    def frame_size(self) -> int:
        # 16-byte stack alignment required by x86-64 System V, ARM64 AAPCS64, RISC-V LP64, x86-32 modern Linux
        raw = self.next_offset + self.word_size
        return ((raw + 15) // 16) * 16


class AssemblyCodeGenerator:
    """Generates clean, ABI-compliant Assembly for N target ISAs from analyzed IR."""

    def __init__(
        self,
        program: Program,
        analysis: AnalysisResult,
        target: str,
        source_language: str = "python",
    ) -> None:
        if target not in _ISA_CONFIGS:
            raise ConversionError(f"Unsupported assembly target: {target}")
        self.program = program
        self.analysis = analysis
        self.target = target
        self.isa = _ISA_CONFIGS[target]
        self.source_language = source_language

        self._label_id = 0
        self._strings: dict[str, str] = {}
        self._string_order: list[tuple[str, str]] = []
        self._floats: dict[float, str] = {}
        self._float_order: list[tuple[str, float]] = []
        self._externs: set[str] = set()
        self._enum_values: dict[tuple[str, str], int] = {}
        self._class_layouts: dict[str, dict[str, int]] = {}
        self._class_sizes: dict[str, int] = {}
        self._lambda_defs: list[FuncDef] = []

        self._lines: list[str] = []
        self._frame: _FrameLayout = _FrameLayout(self.isa.word_size)
        self._epilogue_label: str = ".L_ret_0"
        self._loop_stack: list[tuple[str, str]] = []  # (break_label, continue_label)
        self._current_class: str | None = None
        self._uses_pow_helper = False
        self._uses_abs_helper = False

    # ------------------------------------------------------------------
    # Low-level emitters & helpers
    # ------------------------------------------------------------------

    def _c(self, text: str) -> str:
        return f"{self.isa.comment_prefix} {text}"

    def _emit(self, line: str) -> None:
        self._lines.append(line)

    def _emit_inst(self, inst: str, comment: str = "") -> None:
        if comment:
            self._lines.append(f"    {inst:<34} {self._c(comment)}")
        else:
            self._lines.append(f"    {inst}")

    def _emit_comment(self, text: str, indented: bool = True) -> None:
        prefix = "    " if indented else ""
        self._lines.append(f"{prefix}{self._c(text)}")

    def _next_label(self, prefix: str = "L") -> str:
        self._label_id += 1
        if self.target == "asm_mips":
            return f"{prefix}_{self._label_id}"
        return f".{prefix}_{self._label_id}"

    def _intern_string(self, text: str) -> str:
        if text not in self._strings:
            prefix = "Lstr_" if self.target == "asm_mips" else ".Lstr_"
            label = f"{prefix}{len(self._string_order)}"
            self._strings[text] = label
            self._string_order.append((label, text))
        return self._strings[text]

    def _intern_float(self, val: float) -> str:
        if val not in self._floats:
            prefix = "Lflt_" if self.target == "asm_mips" else ".Lflt_"
            label = f"{prefix}{len(self._float_order)}"
            self._floats[val] = label
            self._float_order.append((label, val))
        return self._floats[val]

    def _expr_type(self, expr: Expr) -> IRType:
        t = self.analysis.expr_types.get(id(expr), UNKNOWN_TYPE)
        if t != UNKNOWN_TYPE:
            return t
        if isinstance(expr, Literal):
            if isinstance(expr.value, bool):
                return BOOL_TYPE
            if isinstance(expr.value, int):
                return INT_TYPE
            if isinstance(expr.value, float):
                return FLOAT_TYPE
            if isinstance(expr.value, str):
                return STRING_TYPE
            if expr.value is None:
                return NULL_TYPE
        if isinstance(expr, Var):
            return self._frame.var_types.get(expr.name, UNKNOWN_TYPE)
        if isinstance(expr, InterpolatedString):
            return STRING_TYPE
        if isinstance(expr, NewObj):
            return ClassType(expr.class_name)
        return UNKNOWN_TYPE

    def _sym_func(self, name: str) -> str:
        clean = _sanitize_symbol(name)
        if clean == "main":
            return "user_main"
        return clean

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def generate(self) -> str:
        self._prepare_enums()
        self._prepare_classes()

        # Pre-collect lambdas into synthetic functions
        self._collect_lambdas(self.program.statements)
        for fn in self.program.functions:
            self._collect_lambdas(fn.body)
        for cls in self.program.classes:
            if cls.constructor:
                self._collect_lambdas(cls.constructor.body)
            for m in cls.methods:
                self._collect_lambdas(m.body)

        func_blocks: list[str] = []

        # 1. Class constructors & methods
        for cls in self.program.classes:
            func_blocks.extend(self._compile_class(cls))

        # 2. User-defined functions + lifted lambdas
        for fn in [*self.program.functions, *self._lambda_defs]:
            func_blocks.append(self._compile_function(fn))

        # 3. Main entry point (top-level statements, or calls user_main if defined)
        func_blocks.append(self._compile_main())

        # 4. Runtime helpers (pow) if referenced
        if self._uses_pow_helper:
            func_blocks.append(self._emit_pow_helper())

        return self._assemble_document(func_blocks)

    def _prepare_enums(self) -> None:
        for enum_def in self.program.enums:
            next_val = 0
            for member_name, expr in enum_def.members:
                if isinstance(expr, Literal) and isinstance(expr.value, int):
                    next_val = int(expr.value)
                self._enum_values[(enum_def.name, member_name)] = next_val
                next_val += 1

    def _prepare_classes(self) -> None:
        ws = self.isa.word_size
        for cls in self.program.classes:
            field_names: list[str] = []
            for f in cls.fields:
                if f.name not in field_names:
                    field_names.append(f.name)
            # Also discover fields assigned via self.<field> in constructor/methods
            for fn in [cls.constructor, *cls.methods]:
                if fn is None:
                    continue
                self._discover_self_fields(fn.body, field_names)
            layout = {fname: idx * ws for idx, fname in enumerate(field_names)}
            self._class_layouts[cls.name] = layout
            self._class_sizes[cls.name] = max(ws, len(field_names) * ws)

    def _discover_self_fields(self, stmts: list[Stmt], out: list[str]) -> None:
        for st in stmts:
            if isinstance(st, (Assign, AugAssign)) and isinstance(st.target, Attr):
                if isinstance(st.target.target, Var) and st.target.target.name in (
                    "self",
                    "this",
                ):
                    if st.target.name not in out:
                        out.append(st.target.name)
            for child in self._iter_child_blocks(st):
                self._discover_self_fields(child, out)

    def _collect_lambdas(self, stmts: list[Stmt]) -> None:
        for st in stmts:
            self._scan_exprs_in_stmt(st)

    def _scan_exprs_in_stmt(self, st: Stmt) -> None:
        for field_val in st.__dict__.values():
            if isinstance(field_val, Expr):
                self._scan_expr_for_lambda(field_val)
            elif isinstance(field_val, list):
                for item in field_val:
                    if isinstance(item, Expr):
                        self._scan_expr_for_lambda(item)
                    elif isinstance(item, Stmt):
                        self._scan_exprs_in_stmt(item)
                    elif isinstance(item, tuple):
                        for sub in item:
                            if isinstance(sub, Expr):
                                self._scan_expr_for_lambda(sub)
                            elif isinstance(sub, list):
                                for s2 in sub:
                                    if isinstance(s2, Stmt):
                                        self._scan_exprs_in_stmt(s2)

    def _scan_expr_for_lambda(self, expr: Expr) -> None:
        if isinstance(expr, Lambda):
            lname = f"__lambda_{len(self._lambda_defs) + 1}"
            body = (
                list(expr.body)
                if expr.body
                else ([Return(expr.expr_body)] if expr.expr_body is not None else [Return(Literal(0))])
            )
            setattr(expr, "_asm_symbol", lname)
            self._lambda_defs.append(FuncDef(name=lname, params=expr.params, body=body))
            self._collect_lambdas(body)
            return
        for field_val in expr.__dict__.values():
            if isinstance(field_val, Expr):
                self._scan_expr_for_lambda(field_val)
            elif isinstance(field_val, list):
                for item in field_val:
                    if isinstance(item, Expr):
                        self._scan_expr_for_lambda(item)
                    elif isinstance(item, tuple):
                        for sub in item:
                            if isinstance(sub, Expr):
                                self._scan_expr_for_lambda(sub)

    def _iter_child_blocks(self, st: Stmt) -> list[list[Stmt]]:
        blocks: list[list[Stmt]] = []
        if isinstance(st, If):
            blocks.append(st.body)
            for _, b in st.elifs:
                blocks.append(b)
            blocks.append(st.orelse)
        elif isinstance(st, (While, DoWhile, ForRange, ForEach, ForCStyle, WithStmt)):
            blocks.append(st.body)
        elif isinstance(st, Switch):
            for _, b in st.cases:
                blocks.append(b)
            blocks.append(st.default)
        elif isinstance(st, TryCatch):
            blocks.extend([st.try_body, st.catch_body, st.finally_body])
        return blocks

    # ------------------------------------------------------------------
    # Pre-scan local variables so stack frame size is known in prologue
    # ------------------------------------------------------------------

    def _prescan_locals(self, stmts: list[Stmt], frame: _FrameLayout) -> None:
        for st in stmts:
            if isinstance(st, VarDecl):
                t = st.type_hint or (self._expr_type(st.value) if st.value else UNKNOWN_TYPE)
                if isinstance(st.value, ListLit) and st.value.elements:
                    frame.alloc_array(st.name, len(st.value.elements))
                    frame.var_types[st.name] = ListType(UNKNOWN_TYPE)
                else:
                    frame.ensure_slot(st.name, t)
            elif isinstance(st, Assign) and isinstance(st.target, Var):
                t = self._expr_type(st.value)
                if isinstance(st.value, ListLit) and st.value.elements and st.target.name not in frame.slots:
                    frame.alloc_array(st.target.name, len(st.value.elements))
                    frame.var_types[st.target.name] = ListType(UNKNOWN_TYPE)
                else:
                    frame.ensure_slot(st.target.name, t)
            elif isinstance(st, AugAssign) and isinstance(st.target, Var):
                frame.ensure_slot(st.target.name)
            elif isinstance(st, ReadInput):
                for tgt in st.targets:
                    if isinstance(tgt, Var):
                        frame.ensure_slot(tgt.name, INT_TYPE)
            elif isinstance(st, ForRange):
                frame.ensure_slot(st.var, INT_TYPE)
                frame.alloc_temp("range_stop")
            elif isinstance(st, ForEach):
                frame.ensure_slot(st.var)
                if st.index_var:
                    frame.ensure_slot(st.index_var, INT_TYPE)
                frame.alloc_temp("foreach_idx")
            elif isinstance(st, ForCStyle):
                if st.init:
                    self._prescan_locals([st.init], frame)
                if st.update:
                    self._prescan_locals([st.update], frame)
            elif isinstance(st, DestructureList):
                for n in st.names:
                    frame.ensure_slot(n)
            elif isinstance(st, DestructureObj):
                for _, local_name, _ in st.bindings:
                    frame.ensure_slot(local_name)
            elif isinstance(st, TryCatch) and st.err_var:
                frame.ensure_slot(st.err_var)
            elif isinstance(st, WithStmt) and st.var:
                frame.ensure_slot(st.var)
            elif isinstance(st, Switch):
                frame.alloc_temp("switch_subj")

            for child in self._iter_child_blocks(st):
                self._prescan_locals(child, frame)

        # Extra scratch slots for nested expression evaluation
        for _ in range(8):
            frame.alloc_temp("expr_spill")

    # ------------------------------------------------------------------
    # Function & Class compilation
    # ------------------------------------------------------------------

    def _compile_class(self, cls: ClassDef) -> list[str]:
        blocks: list[str] = []
        self._current_class = cls.name
        if cls.constructor is not None:
            ctor = FuncDef(
                name=f"{cls.name}_init",
                params=cls.constructor.params,
                body=cls.constructor.body,
            )
            blocks.append(self._compile_function(ctor, prepend_self=True))
        else:
            # Default constructor initializing field defaults
            init_stmts: list[Stmt] = []
            for f in cls.fields:
                if f.default is not None:
                    init_stmts.append(Assign(Attr(Var("self"), f.name), f.default))
            ctor = FuncDef(name=f"{cls.name}_init", params=[], body=init_stmts)
            blocks.append(self._compile_function(ctor, prepend_self=True))

        for m in cls.methods:
            mfn = FuncDef(
                name=f"{cls.name}_{m.name}",
                params=m.params,
                return_type=m.return_type,
                body=m.body,
            )
            blocks.append(self._compile_function(mfn, prepend_self=True))
        self._current_class = None
        return blocks

    def _compile_function(self, fn: FuncDef, *, prepend_self: bool = False) -> str:
        self._lines = []
        self._frame = _FrameLayout(self.isa.word_size)
        self._epilogue_label = self._next_label("L_epilogue")
        self._loop_stack = []

        sym = self._sym_func(fn.name)
        params: list[tuple[str, IRType]] = []
        if prepend_self:
            params.append(("self", ClassType(self._current_class or "")))
            self._frame.ensure_slot("self", ClassType(self._current_class or ""))
            self._frame.slots["this"] = self._frame.slots["self"]
            self._frame.var_types["this"] = ClassType(self._current_class or "")

        p_types = self.analysis.func_param_types.get(fn.name, [])
        for idx, p in enumerate(fn.params):
            if prepend_self and idx == 0 and p.name in ("self", "this"):
                continue
            pt = p.type_hint or (p_types[idx] if idx < len(p_types) else UNKNOWN_TYPE)
            params.append((p.name, pt))
            self._frame.ensure_slot(p.name, pt)

        self._prescan_locals(fn.body, self._frame)
        frame_size = self._frame.frame_size

        sig_params = ", ".join(name for name, _ in params)
        self._emit_comment(f"Function: {fn.name}({sig_params})", indented=False)
        self._emit(f"{sym}:")
        self._emit_prologue(frame_size)

        # Store incoming arguments into their frame slots
        for idx, (pname, _) in enumerate(params):
            self._emit_store_param(idx, pname)

        # Emit function body
        for st in fn.body:
            self._emit_stmt(st)

        # Default return 0 if control reaches end
        self._emit_load_imm(0)
        self._emit(f"{self._epilogue_label}:")
        self._emit_epilogue(frame_size)
        return "\n".join(self._lines)

    def _compile_main(self) -> str:
        self._lines = []
        self._frame = _FrameLayout(self.isa.word_size)
        self._epilogue_label = self._next_label("L_main_epilogue")
        self._loop_stack = []

        self._prescan_locals(self.program.statements, self._frame)
        frame_size = self._frame.frame_size

        self._emit_comment("Program entry point", indented=False)
        self._emit("main:")
        self._emit_prologue(frame_size)

        if self.program.statements:
            for st in self.program.statements:
                self._emit_stmt(st)
        elif any(fn.name == "main" for fn in self.program.functions):
            self._emit_direct_call("user_main", 0)

        self._emit_load_imm(0, comment="exit code 0")
        self._emit(f"{self._epilogue_label}:")
        if self.target == "asm_mips":
            self._emit_inst("li $v0, 10", "syscall 10: exit program")
            self._emit_inst("syscall")
        else:
            self._emit_epilogue(frame_size)
        return "\n".join(self._lines)

    # ------------------------------------------------------------------
    # ISA-specific low-level instruction primitives
    # (Accumulator model: expression evaluation places result in ACC:
    #  x86-64: rax, arm64: x0, riscv64: a0, x86-32: eax)
    # ------------------------------------------------------------------

    def _emit_prologue(self, frame_size: int) -> None:
        if self.target == "asm_x86_64":
            self._emit_inst("push rbp")
            self._emit_inst("mov rbp, rsp")
            self._emit_inst(f"sub rsp, {frame_size}", f"allocate {frame_size}B frame")
        elif self.target == "asm_arm64":
            self._emit_inst("stp x29, x30, [sp, #-16]!")
            self._emit_inst("mov x29, sp")
            if frame_size <= 4080:
                self._emit_inst(f"sub sp, sp, #{frame_size}", f"allocate {frame_size}B frame")
            else:
                self._emit_inst(f"mov x9, #{frame_size}")
                self._emit_inst("sub sp, sp, x9")
        elif self.target == "asm_riscv64":
            total = frame_size + 16
            self._emit_inst(f"addi sp, sp, -{total}", f"allocate {total}B frame")
            self._emit_inst(f"sd ra, {total - 8}(sp)")
            self._emit_inst(f"sd s0, {total - 16}(sp)")
            self._emit_inst(f"addi s0, sp, {total}")
        elif self.target == "asm_x86":
            self._emit_inst("push ebp")
            self._emit_inst("mov ebp, esp")
            self._emit_inst(f"sub esp, {frame_size}", f"allocate {frame_size}B frame")
        elif self.target == "asm_mips":
            total = frame_size + 8
            self._emit_inst(f"addi $sp, $sp, -{total}", f"allocate {total}B frame")
            self._emit_inst(f"sw $ra, {total - 4}($sp)")
            self._emit_inst(f"sw $fp, {total - 8}($sp)")
            self._emit_inst(f"addi $fp, $sp, {total}")

    def _emit_epilogue(self, frame_size: int) -> None:
        if self.target == "asm_x86_64":
            self._emit_inst("mov rsp, rbp")
            self._emit_inst("pop rbp")
            self._emit_inst("ret")
        elif self.target == "asm_arm64":
            self._emit_inst("mov sp, x29")
            self._emit_inst("ldp x29, x30, [sp], #16")
            self._emit_inst("ret")
        elif self.target == "asm_riscv64":
            total = frame_size + 16
            self._emit_inst(f"ld ra, {total - 8}(sp)")
            self._emit_inst(f"ld s0, {total - 16}(sp)")
            self._emit_inst(f"addi sp, sp, {total}")
            self._emit_inst("ret")
        elif self.target == "asm_x86":
            self._emit_inst("mov esp, ebp")
            self._emit_inst("pop ebp")
            self._emit_inst("ret")
        elif self.target == "asm_mips":
            total = frame_size + 8
            self._emit_inst(f"lw $ra, {total - 4}($sp)")
            self._emit_inst(f"lw $fp, {total - 8}($sp)")
            self._emit_inst(f"addi $sp, $sp, {total}")
            self._emit_inst("jr $ra")

    def _emit_store_param(self, index: int, name: str) -> None:
        off = self._frame.slots[name]
        if self.target == "asm_x86_64":
            if index < len(self.isa.arg_regs):
                reg = self.isa.arg_regs[index]
                self._emit_inst(f"mov [rbp - {off}], {reg}", f"param {name}")
            else:
                caller_off = 16 + (index - len(self.isa.arg_regs)) * 8
                self._emit_inst(f"mov rax, [rbp + {caller_off}]", f"stack param {name}")
                self._emit_inst(f"mov [rbp - {off}], rax")
        elif self.target == "asm_arm64":
            if index < len(self.isa.arg_regs):
                reg = self.isa.arg_regs[index]
                self._emit_arm64_str(reg, off, f"param {name}")
            else:
                caller_off = 16 + (index - len(self.isa.arg_regs)) * 8
                self._emit_inst(f"ldr x9, [x29, #{caller_off}]", f"stack param {name}")
                self._emit_arm64_str("x9", off)
        elif self.target == "asm_riscv64":
            if index < len(self.isa.arg_regs):
                reg = self.isa.arg_regs[index]
                self._emit_rv_sd(reg, off + 16, f"param {name}")
            else:
                caller_off = (index - len(self.isa.arg_regs)) * 8
                self._emit_inst(f"ld t0, {caller_off}(s0)", f"stack param {name}")
                self._emit_rv_sd("t0", off + 16)
        elif self.target == "asm_x86":
            caller_off = 8 + index * 4
            self._emit_inst(f"mov eax, [ebp + {caller_off}]", f"param {name}")
            self._emit_inst(f"mov [ebp - {off}], eax")
        elif self.target == "asm_mips":
            if index < len(self.isa.arg_regs):
                reg = self.isa.arg_regs[index]
                self._emit_inst(f"sw {reg}, -{off + 8}($fp)", f"param {name}")
            else:
                caller_off = (index - len(self.isa.arg_regs)) * 4
                self._emit_inst(f"lw $t0, {caller_off}($fp)", f"stack param {name}")
                self._emit_inst(f"sw $t0, -{off + 8}($fp)")

    def _emit_arm64_str(self, reg: str, neg_off: int, comment: str = "") -> None:
        if neg_off <= 256:
            self._emit_inst(f"stur {reg}, [x29, #-{neg_off}]", comment)
        else:
            self._emit_inst(f"mov x15, #{neg_off}")
            self._emit_inst("sub x15, x29, x15")
            self._emit_inst(f"str {reg}, [x15]", comment)

    def _emit_arm64_ldr(self, reg: str, neg_off: int, comment: str = "") -> None:
        if neg_off <= 256:
            self._emit_inst(f"ldur {reg}, [x29, #-{neg_off}]", comment)
        else:
            self._emit_inst(f"mov x15, #{neg_off}")
            self._emit_inst("sub x15, x29, x15")
            self._emit_inst(f"ldr {reg}, [x15]", comment)

    def _emit_rv_sd(self, reg: str, neg_off: int, comment: str = "") -> None:
        if neg_off <= 2048:
            self._emit_inst(f"sd {reg}, -{neg_off}(s0)", comment)
        else:
            self._emit_inst(f"li t6, -{neg_off}")
            self._emit_inst("add t6, s0, t6")
            self._emit_inst(f"sd {reg}, 0(t6)", comment)

    def _emit_rv_ld(self, reg: str, neg_off: int, comment: str = "") -> None:
        if neg_off <= 2048:
            self._emit_inst(f"ld {reg}, -{neg_off}(s0)", comment)
        else:
            self._emit_inst(f"li t6, -{neg_off}")
            self._emit_inst("add t6, s0, t6")
            self._emit_inst(f"ld {reg}, 0(t6)", comment)

    def _emit_load_imm(self, value: int, comment: str = "") -> None:
        if self.target == "asm_x86_64":
            if value == 0:
                self._emit_inst("xor eax, eax", comment)
            else:
                self._emit_inst(f"mov rax, {value}", comment)
        elif self.target == "asm_arm64":
            if -65535 <= value <= 65535:
                self._emit_inst(f"mov x0, #{value}", comment)
            else:
                self._emit_inst(f"ldr x0, ={value}", comment)
        elif self.target == "asm_riscv64":
            self._emit_inst(f"li a0, {value}", comment)
        elif self.target == "asm_x86":
            if value == 0:
                self._emit_inst("xor eax, eax", comment)
            else:
                self._emit_inst(f"mov eax, {value}", comment)
        elif self.target == "asm_mips":
            if value == 0:
                self._emit_inst("move $v0, $zero", comment)
            else:
                self._emit_inst(f"li $v0, {value}", comment)

    def _emit_load_label_addr(self, label: str, comment: str = "") -> None:
        if self.target == "asm_x86_64":
            self._emit_inst(f"lea rax, [rel {label}]", comment)
        elif self.target == "asm_arm64":
            self._emit_inst(f"adrp x0, {label}", comment)
            self._emit_inst(f"add x0, x0, :lo12:{label}")
        elif self.target == "asm_riscv64":
            self._emit_inst(f"la a0, {label}", comment)
        elif self.target == "asm_x86":
            self._emit_inst(f"mov eax, {label}", comment)
        elif self.target == "asm_mips":
            self._emit_inst(f"la $v0, {label}", comment)

    def _emit_load_slot(self, offset: int, comment: str = "") -> None:
        if self.target == "asm_x86_64":
            self._emit_inst(f"mov rax, [rbp - {offset}]", comment)
        elif self.target == "asm_arm64":
            self._emit_arm64_ldr("x0", offset, comment)
        elif self.target == "asm_riscv64":
            self._emit_rv_ld("a0", offset + 16, comment)
        elif self.target == "asm_x86":
            self._emit_inst(f"mov eax, [ebp - {offset}]", comment)
        elif self.target == "asm_mips":
            self._emit_inst(f"lw $v0, -{offset + 8}($fp)", comment)

    def _emit_store_slot(self, offset: int, comment: str = "") -> None:
        if self.target == "asm_x86_64":
            self._emit_inst(f"mov [rbp - {offset}], rax", comment)
        elif self.target == "asm_arm64":
            self._emit_arm64_str("x0", offset, comment)
        elif self.target == "asm_riscv64":
            self._emit_rv_sd("a0", offset + 16, comment)
        elif self.target == "asm_x86":
            self._emit_inst(f"mov [ebp - {offset}], eax", comment)
        elif self.target == "asm_mips":
            self._emit_inst(f"sw $v0, -{offset + 8}($fp)", comment)

    def _emit_load_slot_addr(self, offset: int, comment: str = "") -> None:
        if self.target == "asm_x86_64":
            self._emit_inst(f"lea rax, [rbp - {offset}]", comment)
        elif self.target == "asm_arm64":
            self._emit_inst(f"sub x0, x29, #{offset}", comment)
        elif self.target == "asm_riscv64":
            self._emit_inst(f"addi a0, s0, -{offset + 16}", comment)
        elif self.target == "asm_x86":
            self._emit_inst(f"lea eax, [ebp - {offset}]", comment)
        elif self.target == "asm_mips":
            self._emit_inst(f"addi $v0, $fp, -{offset + 8}", comment)

    def _emit_push_acc(self) -> None:
        if self.target == "asm_x86_64":
            self._emit_inst("push rax")
        elif self.target == "asm_arm64":
            self._emit_inst("str x0, [sp, #-16]!")
        elif self.target == "asm_riscv64":
            self._emit_inst("addi sp, sp, -16")
            self._emit_inst("sd a0, 0(sp)")
        elif self.target == "asm_x86":
            self._emit_inst("push eax")
        elif self.target == "asm_mips":
            self._emit_inst("addi $sp, $sp, -4")
            self._emit_inst("sw $v0, 0($sp)")

    def _emit_pop_to_scratch(self) -> None:
        """Pop saved left operand into secondary register (rcx / x1 / t0 / ecx / $t0)."""
        if self.target == "asm_x86_64":
            self._emit_inst("pop rcx")
        elif self.target == "asm_arm64":
            self._emit_inst("ldr x1, [sp], #16")
        elif self.target == "asm_riscv64":
            self._emit_inst("ld t0, 0(sp)")
            self._emit_inst("addi sp, sp, 16")
        elif self.target == "asm_x86":
            self._emit_inst("pop ecx")
        elif self.target == "asm_mips":
            self._emit_inst("lw $t0, 0($sp)")
            self._emit_inst("addi $sp, $sp, 4")

    def _emit_jmp(self, label: str, comment: str = "") -> None:
        if self.target in ("asm_x86_64", "asm_x86"):
            self._emit_inst(f"jmp {label}", comment)
        elif self.target == "asm_arm64":
            self._emit_inst(f"b {label}", comment)
        elif self.target in ("asm_riscv64", "asm_mips"):
            self._emit_inst(f"j {label}", comment)

    def _emit_jz(self, label: str, comment: str = "") -> None:
        if self.target == "asm_x86_64":
            self._emit_inst("test rax, rax")
            self._emit_inst(f"jz {label}", comment)
        elif self.target == "asm_arm64":
            self._emit_inst(f"cbz x0, {label}", comment)
        elif self.target == "asm_riscv64":
            self._emit_inst(f"beqz a0, {label}", comment)
        elif self.target == "asm_x86":
            self._emit_inst("test eax, eax")
            self._emit_inst(f"jz {label}", comment)
        elif self.target == "asm_mips":
            self._emit_inst(f"beq $v0, $zero, {label}", comment)

    def _emit_jnz(self, label: str, comment: str = "") -> None:
        if self.target == "asm_x86_64":
            self._emit_inst("test rax, rax")
            self._emit_inst(f"jnz {label}", comment)
        elif self.target == "asm_arm64":
            self._emit_inst(f"cbnz x0, {label}", comment)
        elif self.target == "asm_riscv64":
            self._emit_inst(f"bnez a0, {label}", comment)
        elif self.target == "asm_x86":
            self._emit_inst("test eax, eax")
            self._emit_inst(f"jnz {label}", comment)
        elif self.target == "asm_mips":
            self._emit_inst(f"bne $v0, $zero, {label}", comment)

    def _emit_direct_call(self, symbol: str, stack_arg_bytes: int = 0) -> None:
        if self.target == "asm_x86_64":
            self._emit_inst(f"call {symbol}")
            if stack_arg_bytes:
                self._emit_inst(f"add rsp, {stack_arg_bytes}")
        elif self.target == "asm_arm64":
            self._emit_inst(f"bl {symbol}")
            if stack_arg_bytes:
                self._emit_inst(f"add sp, sp, #{stack_arg_bytes}")
        elif self.target == "asm_riscv64":
            self._emit_inst(f"call {symbol}")
            if stack_arg_bytes:
                self._emit_inst(f"addi sp, sp, {stack_arg_bytes}")
        elif self.target == "asm_x86":
            self._emit_inst(f"call {symbol}")
            if stack_arg_bytes:
                self._emit_inst(f"add esp, {stack_arg_bytes}")
        elif self.target == "asm_mips":
            self._emit_inst(f"jal {symbol}")
            if stack_arg_bytes:
                self._emit_inst(f"addi $sp, $sp, {stack_arg_bytes}")

    def _emit_call_with_exprs(
        self, symbol: str, arg_exprs: list[Expr], *, is_variadic: bool = False
    ) -> None:
        """Evaluate arg_exprs and invoke `symbol` following the target ISA ABI."""
        # Evaluate all arguments and push onto stack right-to-left (or temp slots)
        if self.target == "asm_x86":
            # cdecl: push right-to-left directly onto stack
            for arg in reversed(arg_exprs):
                self._emit_expr(arg)
                self._emit_inst("push eax")
            self._emit_direct_call(symbol, len(arg_exprs) * 4)
            return

        # Register-based ABIs (x86-64, ARM64, RISC-V 64, MIPS32 O32)
        # Evaluate right-to-left onto stack so nested calls never clobber arg regs
        n = len(arg_exprs)
        for arg in reversed(arg_exprs):
            self._emit_expr(arg)
            self._emit_push_acc()

        reg_count = min(n, len(self.isa.arg_regs))
        for i in range(reg_count):
            reg = self.isa.arg_regs[i]
            if self.target == "asm_x86_64":
                self._emit_inst(f"pop {reg}")
            elif self.target == "asm_arm64":
                self._emit_inst(f"ldr {reg}, [sp], #16")
            elif self.target == "asm_riscv64":
                self._emit_inst(f"ld {reg}, 0(sp)")
                self._emit_inst("addi sp, sp, 16")
            elif self.target == "asm_mips":
                self._emit_inst(f"lw {reg}, 0($sp)")
                self._emit_inst("addi $sp, $sp, 4")

        overflow = n - reg_count
        if self.target == "asm_x86_64":
            if is_variadic:
                self._emit_inst("xor eax, eax", "0 vector regs for varargs")
            self._emit_direct_call(symbol, overflow * 8)
        elif self.target in ("asm_arm64", "asm_riscv64"):
            self._emit_direct_call(symbol, overflow * 16)
        elif self.target == "asm_mips":
            self._emit_direct_call(symbol, overflow * 4)

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _emit_stmt(self, st: Stmt) -> None:
        if isinstance(st, ImportStmt):
            self._emit_comment(f"import {st.module}")
            return
        if isinstance(st, Pass):
            self._emit_inst("nop")
            return
        if isinstance(st, VarDecl):
            self._emit_vardecl(st)
            return
        if isinstance(st, Assign):
            self._emit_assign(st)
            return
        if isinstance(st, AugAssign):
            self._emit_aug_assign(st)
            return
        if isinstance(st, Print):
            self._emit_print(st)
            return
        if isinstance(st, ReadInput):
            self._emit_read_input(st)
            return
        if isinstance(st, Return):
            if st.value is not None:
                self._emit_expr(st.value)
            else:
                self._emit_load_imm(0)
            self._emit_jmp(self._epilogue_label, "return")
            return
        if isinstance(st, ExprStmt):
            self._emit_expr(st.expr)
            return
        if isinstance(st, If):
            self._emit_if(st)
            return
        if isinstance(st, While):
            self._emit_while(st)
            return
        if isinstance(st, DoWhile):
            self._emit_do_while(st)
            return
        if isinstance(st, ForRange):
            self._emit_for_range(st)
            return
        if isinstance(st, ForCStyle):
            self._emit_for_cstyle(st)
            return
        if isinstance(st, ForEach):
            self._emit_for_each(st)
            return
        if isinstance(st, Switch):
            self._emit_switch(st)
            return
        if isinstance(st, Break):
            if self._loop_stack:
                self._emit_jmp(self._loop_stack[-1][0], "break")
            else:
                self._emit_comment("break (outside loop)")
            return
        if isinstance(st, Continue):
            if self._loop_stack:
                self._emit_jmp(self._loop_stack[-1][1], "continue")
            else:
                self._emit_comment("continue (outside loop)")
            return
        if isinstance(st, AssertStmt):
            ok_lbl = self._next_label("L_assert_ok")
            self._emit_expr(st.test)
            self._emit_jnz(ok_lbl)
            if self.target == "asm_mips":
                self._emit_inst("li $a0, 1", "exit status 1")
                self._emit_inst("li $v0, 17", "syscall 17: exit2")
                self._emit_inst("syscall")
            else:
                self._externs.add("exit")
                self._emit_call_with_exprs("exit", [Literal(1)])
            self._emit(f"{ok_lbl}:")
            return
        if isinstance(st, TryCatch):
            self._emit_comment("try block")
            for sub in st.try_body:
                self._emit_stmt(sub)
            if st.catch_body:
                skip_catch = self._next_label("L_after_catch")
                self._emit_jmp(skip_catch, "skip catch when no error")
                self._emit_comment(f"catch ({st.err_var or '_'})")
                for sub in st.catch_body:
                    self._emit_stmt(sub)
                self._emit(f"{skip_catch}:")
            if st.finally_body:
                self._emit_comment("finally block")
                for sub in st.finally_body:
                    self._emit_stmt(sub)
            return
        if isinstance(st, Throw):
            self._emit_comment("throw error -> exit(1)")
            if self.target == "asm_mips":
                self._emit_inst("li $a0, 1", "exit status 1")
                self._emit_inst("li $v0, 17", "syscall 17: exit2")
                self._emit_inst("syscall")
            else:
                self._externs.add("exit")
                self._emit_call_with_exprs("exit", [Literal(1)])
            return
        if isinstance(st, DestructureList):
            for idx, name in enumerate(st.names):
                slot = self._frame.ensure_slot(name)
                self._emit_expr(Index(st.value, Literal(idx)))
                self._emit_store_slot(slot, f"destructure {name}")
            return
        if isinstance(st, DestructureObj):
            for key, local_name, default_expr in st.bindings:
                slot = self._frame.ensure_slot(local_name)
                if default_expr is not None:
                    self._emit_expr(default_expr)
                else:
                    self._emit_expr(Attr(st.value, key))
                self._emit_store_slot(slot, f"destructure {local_name}")
            return
        if isinstance(st, WithStmt):
            if st.var:
                slot = self._frame.ensure_slot(st.var)
                self._emit_expr(st.context)
                self._emit_store_slot(slot, f"with {st.var}")
            for sub in st.body:
                self._emit_stmt(sub)
            return
        if isinstance(st, DeleteStmt):
            self._emit_comment("delete statement")
            self._emit_inst("nop")
            return
        if isinstance(st, FuncDef):
            self._emit_comment(f"nested function {st.name}")
            return
        self._emit_comment(f"unhandled statement {type(st).__name__}")

    def _emit_vardecl(self, st: VarDecl) -> None:
        if isinstance(st.value, ListLit) and st.value.elements:
            base = self._frame.slots.get(st.name)
            if base is None:
                base = self._frame.alloc_array(st.name, len(st.value.elements))
            self._emit_comment(f"array {st.name}[{len(st.value.elements)}]")
            for idx, elem in enumerate(st.value.elements):
                self._emit_expr(elem)
                self._emit_store_slot(base - idx * self.isa.word_size, f"{st.name}[{idx}]")
            return
        slot = self._frame.ensure_slot(
            st.name, st.type_hint or (self._expr_type(st.value) if st.value else UNKNOWN_TYPE)
        )
        if st.value is not None:
            self._emit_expr(st.value)
        else:
            self._emit_load_imm(0)
        self._emit_store_slot(slot, f"{st.name} = ...")

    def _emit_assign(self, st: Assign) -> None:
        if isinstance(st.target, Var):
            if isinstance(st.value, ListLit) and st.value.elements:
                base = self._frame.slots.get(st.target.name)
                if base is None:
                    base = self._frame.alloc_array(st.target.name, len(st.value.elements))
                for idx, elem in enumerate(st.value.elements):
                    self._emit_expr(elem)
                    self._emit_store_slot(
                        base - idx * self.isa.word_size, f"{st.target.name}[{idx}]"
                    )
                return
            slot = self._frame.ensure_slot(st.target.name, self._expr_type(st.value))
            self._emit_expr(st.value)
            self._emit_store_slot(slot, f"{st.target.name} = ...")
            return
        if isinstance(st.target, Attr):
            self._emit_attr_store(st.target, st.value)
            return
        if isinstance(st.target, Index):
            self._emit_index_store(st.target, st.value)
            return
        self._emit_expr(st.value)

    def _emit_aug_assign(self, st: AugAssign) -> None:
        combined = BinOp(st.target, st.op, st.value)
        self._emit_assign(Assign(st.target, combined))

    def _emit_attr_store(self, attr: Attr, val_expr: Expr) -> None:
        field_off = self._resolve_field_offset(attr)
        self._emit_expr(attr.target)
        self._emit_push_acc()
        self._emit_expr(val_expr)
        self._emit_pop_to_scratch()  # base ptr in rcx / x1 / t0 / ecx
        if self.target == "asm_x86_64":
            self._emit_inst(f"mov [rcx + {field_off}], rax", f".{attr.name} = ...")
        elif self.target == "asm_arm64":
            self._emit_inst(f"str x0, [x1, #{field_off}]", f".{attr.name} = ...")
        elif self.target == "asm_riscv64":
            self._emit_inst(f"sd a0, {field_off}(t0)", f".{attr.name} = ...")
        elif self.target == "asm_x86":
            self._emit_inst(f"mov [ecx + {field_off}], eax", f".{attr.name} = ...")
        elif self.target == "asm_mips":
            self._emit_inst(f"sw $v0, {field_off}($t0)", f".{attr.name} = ...")

    def _emit_index_store(self, idx_expr: Index, val_expr: Expr) -> None:
        self._emit_expr(idx_expr.target)
        self._emit_push_acc()
        self._emit_expr(idx_expr.index)
        self._emit_push_acc()
        self._emit_expr(val_expr)
        # Stack: [index, base], ACC = value
        ws = self.isa.word_size
        if self.target == "asm_x86_64":
            self._emit_inst("pop rdx", "index")
            self._emit_inst("pop rcx", "base ptr")
            self._emit_inst(f"mov [rcx + rdx*{ws}], rax", "arr[i] = val")
        elif self.target == "asm_arm64":
            self._emit_inst("ldr x2, [sp], #16", "index")
            self._emit_inst("ldr x1, [sp], #16", "base ptr")
            self._emit_inst("str x0, [x1, x2, lsl #3]", "arr[i] = val")
        elif self.target == "asm_riscv64":
            self._emit_inst("ld t1, 0(sp)", "index")
            self._emit_inst("addi sp, sp, 16")
            self._emit_inst("ld t0, 0(sp)", "base ptr")
            self._emit_inst("addi sp, sp, 16")
            self._emit_inst("slli t1, t1, 3")
            self._emit_inst("add t0, t0, t1")
            self._emit_inst("sd a0, 0(t0)", "arr[i] = val")
        elif self.target == "asm_x86":
            self._emit_inst("pop edx", "index")
            self._emit_inst("pop ecx", "base ptr")
            self._emit_inst(f"mov [ecx + edx*{ws}], eax", "arr[i] = val")
        elif self.target == "asm_mips":
            self._emit_inst("lw $t1, 0($sp)", "index")
            self._emit_inst("addi $sp, $sp, 4")
            self._emit_inst("lw $t0, 0($sp)", "base ptr")
            self._emit_inst("addi $sp, $sp, 4")
            self._emit_inst("sll $t1, $t1, 2")
            self._emit_inst("add $t0, $t0, $t1")
            self._emit_inst("sw $v0, 0($t0)", "arr[i] = val")

    def _emit_mips_print_expr(self, expr: Expr) -> None:
        self._emit_expr(expr)
        t = self._expr_type(expr)
        self._emit_inst("move $a0, $v0")
        if t == STRING_TYPE:
            self._emit_inst("li $v0, 4", "syscall 4: print_string")
        else:
            self._emit_inst("li $v0, 1", "syscall 1: print_int")
        self._emit_inst("syscall")

    def _emit_print(self, st: Print) -> None:
        if self.target == "asm_mips":
            nl_lbl = self._intern_string("\n")
            if not st.args:
                self._emit_inst(f"la $a0, {nl_lbl}")
                self._emit_inst("li $v0, 4", "syscall 4: print newline")
                self._emit_inst("syscall")
                return
            sp_lbl = self._intern_string(" ") if len(st.args) > 1 else ""
            for idx, arg in enumerate(st.args):
                if idx > 0:
                    self._emit_inst(f"la $a0, {sp_lbl}")
                    self._emit_inst("li $v0, 4", "print space")
                    self._emit_inst("syscall")
                if isinstance(arg, InterpolatedString):
                    for part in arg.parts:
                        self._emit_mips_print_expr(part)
                else:
                    self._emit_mips_print_expr(arg)
            self._emit_inst(f"la $a0, {nl_lbl}")
            self._emit_inst("li $v0, 4", "syscall 4: print newline")
            self._emit_inst("syscall")
            return

        self._externs.add("printf")
        if not st.args:
            fmt_lbl = self._intern_string("\n")
            self._emit_call_with_exprs("printf", [_LabelAddrExpr(fmt_lbl)], is_variadic=True)
            return

        # Flatten interpolated strings into printf format segments
        fmt_parts: list[str] = []
        call_args: list[Expr] = []
        for idx, arg in enumerate(st.args):
            if idx > 0:
                fmt_parts.append(" ")
            if isinstance(arg, InterpolatedString):
                for part in arg.parts:
                    if isinstance(part, Literal) and isinstance(part.value, str):
                        fmt_parts.append(part.value.replace("%", "%%"))
                    else:
                        fmt_parts.append(self._printf_spec_for(part))
                        call_args.append(part)
            else:
                fmt_parts.append(self._printf_spec_for(arg))
                call_args.append(arg)

        fmt_str = "".join(fmt_parts) + "\n"
        fmt_lbl = self._intern_string(fmt_str)
        self._emit_call_with_exprs(
            "printf", [_LabelAddrExpr(fmt_lbl), *call_args], is_variadic=True
        )

    def _printf_spec_for(self, expr: Expr) -> str:
        t = self._expr_type(expr)
        if t == STRING_TYPE:
            return "%s"
        if t == FLOAT_TYPE:
            return "%g"
        return self.isa.int_fmt

    def _emit_read_input(self, st: ReadInput) -> None:
        if self.target == "asm_mips":
            for tgt in st.targets:
                if isinstance(tgt, Var):
                    slot = self._frame.ensure_slot(tgt.name, INT_TYPE)
                    self._emit_inst("li $v0, 5", f"syscall 5: read_int -> {tgt.name}")
                    self._emit_inst("syscall")
                    self._emit_store_slot(slot, f"{tgt.name} = input")
            return
        self._externs.add("scanf")
        fmt_lbl = self._intern_string(self.isa.int_fmt)
        for tgt in st.targets:
            if isinstance(tgt, Var):
                slot = self._frame.ensure_slot(tgt.name, INT_TYPE)
                self._emit_call_with_exprs(
                    "scanf",
                    [_LabelAddrExpr(fmt_lbl), _SlotAddrExpr(slot, tgt.name)],
                    is_variadic=True,
                )

    def _emit_if(self, st: If) -> None:
        end_lbl = self._next_label("L_if_end")
        branches: list[tuple[Expr, list[Stmt]]] = [(st.test, st.body), *st.elifs]
        for idx, (cond, body) in enumerate(branches):
            has_next = (idx + 1 < len(branches)) or bool(st.orelse)
            false_lbl = self._next_label("L_if_next") if has_next else end_lbl
            self._emit_expr(cond)
            self._emit_jz(false_lbl)
            for sub in body:
                self._emit_stmt(sub)
            if has_next:
                self._emit_jmp(end_lbl)
                self._emit(f"{false_lbl}:")
        if st.orelse:
            for sub in st.orelse:
                self._emit_stmt(sub)
        self._emit(f"{end_lbl}:")

    def _emit_while(self, st: While) -> None:
        cond_lbl = self._next_label("L_while_cond")
        end_lbl = self._next_label("L_while_end")
        self._loop_stack.append((end_lbl, cond_lbl))
        self._emit(f"{cond_lbl}:")
        self._emit_expr(st.test)
        self._emit_jz(end_lbl)
        for sub in st.body:
            self._emit_stmt(sub)
        self._emit_jmp(cond_lbl)
        self._emit(f"{end_lbl}:")
        self._loop_stack.pop()

    def _emit_do_while(self, st: DoWhile) -> None:
        body_lbl = self._next_label("L_do_body")
        cond_lbl = self._next_label("L_do_cond")
        end_lbl = self._next_label("L_do_end")
        self._loop_stack.append((end_lbl, cond_lbl))
        self._emit(f"{body_lbl}:")
        for sub in st.body:
            self._emit_stmt(sub)
        self._emit(f"{cond_lbl}:")
        self._emit_expr(st.test)
        self._emit_jnz(body_lbl)
        self._emit(f"{end_lbl}:")
        self._loop_stack.pop()

    def _emit_for_range(self, st: ForRange) -> None:
        var_slot = self._frame.ensure_slot(st.var, INT_TYPE)
        stop_slot = self._frame.alloc_temp("range_stop")

        # Initialize loop variable and evaluate stop once
        self._emit_expr(st.start)
        self._emit_store_slot(var_slot, f"{st.var} = start")
        self._emit_expr(st.stop)
        self._emit_store_slot(stop_slot, "range stop")

        step_expr = st.step if st.step is not None else Literal(1)
        is_neg_step = (
            isinstance(step_expr, Literal)
            and isinstance(step_expr.value, (int, float))
            and step_expr.value < 0
        ) or (
            isinstance(step_expr, UnaryOp)
            and step_expr.op == "-"
            and isinstance(step_expr.operand, Literal)
        )
        if is_neg_step:
            cmp_op = ">=" if st.inclusive else ">"
        else:
            cmp_op = "<=" if st.inclusive else "<"

        cond_lbl = self._next_label("L_for_cond")
        step_lbl = self._next_label("L_for_step")
        end_lbl = self._next_label("L_for_end")
        self._loop_stack.append((end_lbl, step_lbl))

        self._emit(f"{cond_lbl}:")
        self._emit_load_slot(var_slot, st.var)
        self._emit_push_acc()
        self._emit_load_slot(stop_slot, "stop")
        self._emit_compare_popped(cmp_op)
        self._emit_jz(end_lbl)

        for sub in st.body:
            self._emit_stmt(sub)

        self._emit(f"{step_lbl}:")
        self._emit_expr(BinOp(Var(st.var), "+", step_expr))
        self._emit_store_slot(var_slot, f"{st.var} += step")
        self._emit_jmp(cond_lbl)
        self._emit(f"{end_lbl}:")
        self._loop_stack.pop()

    def _emit_for_cstyle(self, st: ForCStyle) -> None:
        if st.init is not None:
            self._emit_stmt(st.init)
        cond_lbl = self._next_label("L_forc_cond")
        upd_lbl = self._next_label("L_forc_upd")
        end_lbl = self._next_label("L_forc_end")
        self._loop_stack.append((end_lbl, upd_lbl))

        self._emit(f"{cond_lbl}:")
        if st.cond is not None:
            self._emit_expr(st.cond)
            self._emit_jz(end_lbl)
        for sub in st.body:
            self._emit_stmt(sub)
        self._emit(f"{upd_lbl}:")
        if st.update is not None:
            self._emit_stmt(st.update)
        self._emit_jmp(cond_lbl)
        self._emit(f"{end_lbl}:")
        self._loop_stack.pop()

    def _emit_for_each(self, st: ForEach) -> None:
        arr_len = 0
        if isinstance(st.iterable, Var):
            arr_len = self._frame.array_lengths.get(st.iterable.name, 0)
        elif isinstance(st.iterable, ListLit):
            arr_len = len(st.iterable.elements)

        idx_name = st.index_var or f"__idx_{self._label_id}"
        idx_slot = self._frame.ensure_slot(idx_name, INT_TYPE)
        var_slot = self._frame.ensure_slot(st.var)

        self._emit_load_imm(0)
        self._emit_store_slot(idx_slot, f"{idx_name} = 0")

        cond_lbl = self._next_label("L_each_cond")
        step_lbl = self._next_label("L_each_step")
        end_lbl = self._next_label("L_each_end")
        self._loop_stack.append((end_lbl, step_lbl))

        self._emit(f"{cond_lbl}:")
        self._emit_expr(Compare(Var(idx_name), "<", Literal(arr_len or 1)))
        self._emit_jz(end_lbl)
        self._emit_expr(Index(st.iterable, Var(idx_name)))
        self._emit_store_slot(var_slot, st.var)
        for sub in st.body:
            self._emit_stmt(sub)
        self._emit(f"{step_lbl}:")
        self._emit_expr(BinOp(Var(idx_name), "+", Literal(1)))
        self._emit_store_slot(idx_slot, f"{idx_name}++")
        self._emit_jmp(cond_lbl)
        self._emit(f"{end_lbl}:")
        self._loop_stack.pop()

    def _emit_switch(self, st: Switch) -> None:
        subj_slot = self._frame.alloc_temp("switch_subj")
        self._emit_expr(st.subject)
        self._emit_store_slot(subj_slot, "switch subject")

        end_lbl = self._next_label("L_switch_end")
        case_labels = [self._next_label("L_case") for _ in st.cases]
        default_lbl = self._next_label("L_default") if st.default else end_lbl

        # Dispatch comparisons
        for (patterns, _), c_lbl in zip(st.cases, case_labels):
            for pat in patterns:
                self._emit_load_slot(subj_slot)
                self._emit_push_acc()
                self._emit_expr(pat)
                self._emit_compare_popped("==")
                self._emit_jnz(c_lbl)
        self._emit_jmp(default_lbl)

        # Case bodies (break jumps to end_lbl)
        self._loop_stack.append((end_lbl, end_lbl))
        for (_, body), c_lbl in zip(st.cases, case_labels):
            self._emit(f"{c_lbl}:")
            for sub in body:
                self._emit_stmt(sub)
            self._emit_jmp(end_lbl)
        if st.default:
            self._emit(f"{default_lbl}:")
            for sub in st.default:
                self._emit_stmt(sub)
        self._emit(f"{end_lbl}:")
        self._loop_stack.pop()

    # ------------------------------------------------------------------
    # Expressions (evaluate into ACC)
    # ------------------------------------------------------------------

    def _emit_expr(self, expr: Expr) -> None:
        if isinstance(expr, _LabelAddrExpr):
            self._emit_load_label_addr(expr.label)
            return
        if isinstance(expr, _SlotAddrExpr):
            self._emit_load_slot_addr(expr.offset, f"&{expr.name}")
            return
        if isinstance(expr, _SlotLoadExpr):
            self._emit_load_slot(expr.offset, expr.name)
            return
        if isinstance(expr, _NoOpExpr):
            return
        if isinstance(expr, Literal):
            self._emit_literal(expr)
            return
        if isinstance(expr, Var):
            if expr.name in self._frame.array_lengths:
                self._emit_load_slot_addr(self._frame.slots[expr.name], f"&{expr.name}[0]")
            elif expr.name in self._frame.slots:
                self._emit_load_slot(self._frame.slots[expr.name], expr.name)
            else:
                self._emit_load_imm(0, f"global/undef {expr.name}")
            return
        if isinstance(expr, UnaryOp):
            self._emit_unary(expr)
            return
        if isinstance(expr, BinOp):
            self._emit_binop(expr)
            return
        if isinstance(expr, Compare):
            self._emit_compare(expr)
            return
        if isinstance(expr, BoolOp):
            self._emit_boolop(expr)
            return
        if isinstance(expr, Ternary):
            else_lbl = self._next_label("L_tern_else")
            end_lbl = self._next_label("L_tern_end")
            self._emit_expr(expr.test)
            self._emit_jz(else_lbl)
            self._emit_expr(expr.if_true)
            self._emit_jmp(end_lbl)
            self._emit(f"{else_lbl}:")
            self._emit_expr(expr.if_false)
            self._emit(f"{end_lbl}:")
            return
        if isinstance(expr, NullishCoalesce):
            end_lbl = self._next_label("L_nullish_end")
            self._emit_expr(expr.left)
            self._emit_jnz(end_lbl)
            self._emit_expr(expr.right)
            self._emit(f"{end_lbl}:")
            return
        if isinstance(expr, Call):
            self._emit_call(expr)
            return
        if isinstance(expr, MethodCall):
            self._emit_method_call(expr)
            return
        if isinstance(expr, NewObj):
            self._emit_new_obj(expr)
            return
        if isinstance(expr, Attr):
            self._emit_attr_load(expr)
            return
        if isinstance(expr, Index):
            self._emit_index_load(expr)
            return
        if isinstance(expr, InterpolatedString):
            # Fallback string representation when used outside print()
            combined = "".join(
                p.value if isinstance(p, Literal) and isinstance(p.value, str) else "{}"
                for p in expr.parts
            )
            lbl = self._intern_string(combined)
            self._emit_load_label_addr(lbl, "interpolated string")
            return
        if isinstance(expr, (ListLit, SetLit)):
            if expr.elements:
                base = self._frame.alloc_array(f"__lit_{self._label_id}", len(expr.elements))
                for idx, elem in enumerate(expr.elements):
                    self._emit_expr(elem)
                    self._emit_store_slot(base - idx * self.isa.word_size)
                self._emit_load_slot_addr(base, "list literal addr")
            else:
                self._emit_load_imm(0, "empty list")
            return
        if isinstance(expr, MapLit):
            self._emit_load_imm(0, f"map literal ({len(expr.entries)} entries)")
            return
        if isinstance(expr, Lambda):
            sym = getattr(expr, "_asm_symbol", "0")
            self._emit_load_label_addr(sym, "lambda ptr")
            return
        if isinstance(expr, (Await, Spread)):
            self._emit_expr(expr.expr)
            return
        if isinstance(expr, RegexLit):
            lbl = self._intern_string(expr.pattern)
            self._emit_load_label_addr(lbl, "regex pattern")
            return
        if isinstance(expr, TypeOf):
            tname = getattr(self._expr_type(expr.operand), "name", "object")
            lbl = self._intern_string(str(tname))
            self._emit_load_label_addr(lbl, "typeof")
            return
        if isinstance(expr, InstanceOf):
            self._emit_load_imm(1, f"instanceof {expr.class_name}")
            return
        if isinstance(expr, Slice):
            self._emit_expr(expr.target)
            return
        if isinstance(expr, SuperCall):
            self._emit_load_imm(0, "super call")
            return
        self._emit_load_imm(0, f"expr {type(expr).__name__}")

    def _emit_literal(self, lit: Literal) -> None:
        v = lit.value
        if v is None:
            self._emit_load_imm(0, "null")
        elif isinstance(v, bool):
            self._emit_load_imm(1 if v else 0, "true" if v else "false")
        elif isinstance(v, int):
            self._emit_load_imm(v)
        elif isinstance(v, float):
            lbl = self._intern_float(v)
            if self.target == "asm_x86_64":
                self._emit_inst(f"movsd xmm0, [rel {lbl}]", f"float {v}")
                self._emit_inst("movq rax, xmm0")
            elif self.target == "asm_arm64":
                self._emit_inst(f"adrp x9, {lbl}", f"float {v}")
                self._emit_inst(f"ldr d0, [x9, :lo12:{lbl}]")
                self._emit_inst("fmov x0, d0")
            elif self.target == "asm_riscv64":
                self._emit_inst(f"la t0, {lbl}", f"float {v}")
                self._emit_inst("fld fa0, 0(t0)")
                self._emit_inst("fmv.x.d a0, fa0")
            elif self.target == "asm_x86":
                self._emit_inst(f"mov eax, {int(v)}", f"float {v} (int trunc)")
            elif self.target == "asm_mips":
                self._emit_inst(f"l.d $f0, {lbl}", f"float {v}")
                self._emit_inst("mfc1 $v0, $f0")
        elif isinstance(v, str):
            lbl = self._intern_string(v)
            self._emit_load_label_addr(lbl, f'"{v[:24]}"')

    def _emit_unary(self, expr: UnaryOp) -> None:
        self._emit_expr(expr.operand)
        if expr.op == "+":
            return
        if expr.op == "-":
            if self.target == "asm_x86_64":
                self._emit_inst("neg rax")
            elif self.target == "asm_arm64":
                self._emit_inst("neg x0, x0")
            elif self.target == "asm_riscv64":
                self._emit_inst("neg a0, a0")
            elif self.target == "asm_x86":
                self._emit_inst("neg eax")
            elif self.target == "asm_mips":
                self._emit_inst("subu $v0, $zero, $v0")
        elif expr.op == "~":
            if self.target == "asm_x86_64":
                self._emit_inst("not rax")
            elif self.target == "asm_arm64":
                self._emit_inst("mvn x0, x0")
            elif self.target == "asm_riscv64":
                self._emit_inst("not a0, a0")
            elif self.target == "asm_x86":
                self._emit_inst("not eax")
            elif self.target == "asm_mips":
                self._emit_inst("nor $v0, $v0, $zero")
        elif expr.op == "not":
            if self.target == "asm_x86_64":
                self._emit_inst("test rax, rax")
                self._emit_inst("sete al")
                self._emit_inst("movzx rax, al")
            elif self.target == "asm_arm64":
                self._emit_inst("cmp x0, #0")
                self._emit_inst("cset x0, eq")
            elif self.target == "asm_riscv64":
                self._emit_inst("seqz a0, a0")
            elif self.target == "asm_x86":
                self._emit_inst("test eax, eax")
                self._emit_inst("sete al")
                self._emit_inst("movzx eax, al")
            elif self.target == "asm_mips":
                self._emit_inst("sltiu $v0, $v0, 1")

    def _emit_binop(self, expr: BinOp) -> None:
        if expr.op == "**":
            self._uses_pow_helper = True
            self._emit_call_with_exprs("__vops_ipow", [expr.left, expr.right])
            return

        self._emit_expr(expr.left)
        self._emit_push_acc()
        self._emit_expr(expr.right)
        self._emit_pop_to_scratch()  # left in rcx / x1 / t0 / ecx; right in ACC

        op = expr.op
        if self.target == "asm_x86_64":
            if op == "+":
                self._emit_inst("add rax, rcx")
            elif op == "-":
                self._emit_inst("sub rcx, rax")
                self._emit_inst("mov rax, rcx")
            elif op == "*":
                self._emit_inst("imul rax, rcx")
            elif op in ("/", "//"):
                self._emit_inst("mov r8, rax", "divisor")
                self._emit_inst("mov rax, rcx", "dividend")
                self._emit_inst("cqo")
                self._emit_inst("idiv r8")
            elif op == "%":
                self._emit_inst("mov r8, rax", "divisor")
                self._emit_inst("mov rax, rcx", "dividend")
                self._emit_inst("cqo")
                self._emit_inst("idiv r8")
                self._emit_inst("mov rax, rdx", "remainder")
            elif op == "&":
                self._emit_inst("and rax, rcx")
            elif op == "|":
                self._emit_inst("or rax, rcx")
            elif op == "^":
                self._emit_inst("xor rax, rcx")
            elif op == "<<":
                self._emit_inst("xchg rax, rcx", "rax=lhs, cl=shift")
                self._emit_inst("shl rax, cl")
            elif op == ">>":
                self._emit_inst("xchg rax, rcx", "rax=lhs, cl=shift")
                self._emit_inst("sar rax, cl")
        elif self.target == "asm_arm64":
            if op == "+":
                self._emit_inst("add x0, x1, x0")
            elif op == "-":
                self._emit_inst("sub x0, x1, x0")
            elif op == "*":
                self._emit_inst("mul x0, x1, x0")
            elif op in ("/", "//"):
                self._emit_inst("sdiv x0, x1, x0")
            elif op == "%":
                self._emit_inst("sdiv x2, x1, x0")
                self._emit_inst("msub x0, x2, x0, x1", "x1 - (x1/x0)*x0")
            elif op == "&":
                self._emit_inst("and x0, x1, x0")
            elif op == "|":
                self._emit_inst("orr x0, x1, x0")
            elif op == "^":
                self._emit_inst("eor x0, x1, x0")
            elif op == "<<":
                self._emit_inst("lsl x0, x1, x0")
            elif op == ">>":
                self._emit_inst("asr x0, x1, x0")
        elif self.target == "asm_riscv64":
            if op == "+":
                self._emit_inst("add a0, t0, a0")
            elif op == "-":
                self._emit_inst("sub a0, t0, a0")
            elif op == "*":
                self._emit_inst("mul a0, t0, a0")
            elif op in ("/", "//"):
                self._emit_inst("div a0, t0, a0")
            elif op == "%":
                self._emit_inst("rem a0, t0, a0")
            elif op == "&":
                self._emit_inst("and a0, t0, a0")
            elif op == "|":
                self._emit_inst("or a0, t0, a0")
            elif op == "^":
                self._emit_inst("xor a0, t0, a0")
            elif op == "<<":
                self._emit_inst("sll a0, t0, a0")
            elif op == ">>":
                self._emit_inst("sra a0, t0, a0")
        elif self.target == "asm_x86":
            if op == "+":
                self._emit_inst("add eax, ecx")
            elif op == "-":
                self._emit_inst("sub ecx, eax")
                self._emit_inst("mov eax, ecx")
            elif op == "*":
                self._emit_inst("imul eax, ecx")
            elif op in ("/", "//"):
                self._emit_inst("mov ebx, eax", "divisor")
                self._emit_inst("mov eax, ecx", "dividend")
                self._emit_inst("cdq")
                self._emit_inst("idiv ebx")
            elif op == "%":
                self._emit_inst("mov ebx, eax", "divisor")
                self._emit_inst("mov eax, ecx", "dividend")
                self._emit_inst("cdq")
                self._emit_inst("idiv ebx")
                self._emit_inst("mov eax, edx", "remainder")
            elif op == "&":
                self._emit_inst("and eax, ecx")
            elif op == "|":
                self._emit_inst("or eax, ecx")
            elif op == "^":
                self._emit_inst("xor eax, ecx")
            elif op == "<<":
                self._emit_inst("xchg eax, ecx")
                self._emit_inst("shl eax, cl")
            elif op == ">>":
                self._emit_inst("xchg eax, ecx")
                self._emit_inst("sar eax, cl")
        elif self.target == "asm_mips":
            if op == "+":
                self._emit_inst("add $v0, $t0, $v0")
            elif op == "-":
                self._emit_inst("sub $v0, $t0, $v0")
            elif op == "*":
                self._emit_inst("mul $v0, $t0, $v0")
            elif op in ("/", "//"):
                self._emit_inst("div $t0, $v0")
                self._emit_inst("mflo $v0", "quotient")
            elif op == "%":
                self._emit_inst("div $t0, $v0")
                self._emit_inst("mfhi $v0", "remainder")
            elif op == "&":
                self._emit_inst("and $v0, $t0, $v0")
            elif op == "|":
                self._emit_inst("or $v0, $t0, $v0")
            elif op == "^":
                self._emit_inst("xor $v0, $t0, $v0")
            elif op == "<<":
                self._emit_inst("sllv $v0, $t0, $v0")
            elif op == ">>":
                self._emit_inst("srav $v0, $t0, $v0")

    def _emit_compare(self, expr: Compare) -> None:
        if expr.op in ("in", "not in"):
            self._externs.add("strstr")
            self._emit_call_with_exprs("strstr", [expr.right, expr.left])
            if expr.op == "in":
                self._emit_to_bool()
            else:
                self._emit_unary(UnaryOp("not", _NoOpExpr()))
            return
        self._emit_expr(expr.left)
        self._emit_push_acc()
        self._emit_expr(expr.right)
        self._emit_compare_popped(expr.op)

    def _emit_to_bool(self) -> None:
        if self.target == "asm_x86_64":
            self._emit_inst("test rax, rax")
            self._emit_inst("setne al")
            self._emit_inst("movzx rax, al")
        elif self.target == "asm_arm64":
            self._emit_inst("cmp x0, #0")
            self._emit_inst("cset x0, ne")
        elif self.target == "asm_riscv64":
            self._emit_inst("snez a0, a0")
        elif self.target == "asm_x86":
            self._emit_inst("test eax, eax")
            self._emit_inst("setne al")
            self._emit_inst("movzx eax, al")
        elif self.target == "asm_mips":
            self._emit_inst("sltu $v0, $zero, $v0")

    def _emit_compare_popped(self, op: str) -> None:
        """Compare saved left (on stack) against right (in ACC); result 0/1 in ACC."""
        self._emit_pop_to_scratch()  # left in rcx / x1 / t0 / ecx / $t0; right in ACC
        if self.target == "asm_x86_64":
            cc = {"==": "sete", "!=": "setne", "<": "setl", "<=": "setle", ">": "setg", ">=": "setge"}.get(op, "sete")
            self._emit_inst("cmp rcx, rax")
            self._emit_inst(f"{cc} al")
            self._emit_inst("movzx rax, al")
        elif self.target == "asm_arm64":
            cc = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}.get(op, "eq")
            self._emit_inst("cmp x1, x0")
            self._emit_inst(f"cset x0, {cc}")
        elif self.target == "asm_riscv64":
            if op == "==":
                self._emit_inst("sub a0, t0, a0")
                self._emit_inst("seqz a0, a0")
            elif op == "!=":
                self._emit_inst("sub a0, t0, a0")
                self._emit_inst("snez a0, a0")
            elif op == "<":
                self._emit_inst("slt a0, t0, a0")
            elif op == ">":
                self._emit_inst("slt a0, a0, t0")
            elif op == "<=":
                self._emit_inst("slt a0, a0, t0")
                self._emit_inst("xori a0, a0, 1")
            elif op == ">=":
                self._emit_inst("slt a0, t0, a0")
                self._emit_inst("xori a0, a0, 1")
            else:
                self._emit_inst("sub a0, t0, a0")
                self._emit_inst("seqz a0, a0")
        elif self.target == "asm_x86":
            cc = {"==": "sete", "!=": "setne", "<": "setl", "<=": "setle", ">": "setg", ">=": "setge"}.get(op, "sete")
            self._emit_inst("cmp ecx, eax")
            self._emit_inst(f"{cc} al")
            self._emit_inst("movzx eax, al")
        elif self.target == "asm_mips":
            if op == "==":
                self._emit_inst("xor $v0, $t0, $v0")
                self._emit_inst("sltiu $v0, $v0, 1")
            elif op == "!=":
                self._emit_inst("xor $v0, $t0, $v0")
                self._emit_inst("sltu $v0, $zero, $v0")
            elif op == "<":
                self._emit_inst("slt $v0, $t0, $v0")
            elif op == ">":
                self._emit_inst("slt $v0, $v0, $t0")
            elif op == "<=":
                self._emit_inst("slt $v0, $v0, $t0")
                self._emit_inst("xori $v0, $v0, 1")
            elif op == ">=":
                self._emit_inst("slt $v0, $t0, $v0")
                self._emit_inst("xori $v0, $v0, 1")
            else:
                self._emit_inst("xor $v0, $t0, $v0")
                self._emit_inst("sltiu $v0, $v0, 1")

    def _emit_boolop(self, expr: BoolOp) -> None:
        if not expr.values:
            self._emit_load_imm(0)
            return
        end_lbl = self._next_label("L_bool_end")
        for idx, val in enumerate(expr.values):
            self._emit_expr(val)
            if idx + 1 < len(expr.values):
                if expr.op == "and":
                    self._emit_jz(end_lbl, "short-circuit &&")
                else:
                    self._emit_jnz(end_lbl, "short-circuit ||")
        self._emit(f"{end_lbl}:")

    def _emit_call(self, expr: Call) -> None:
        fname = expr.func
        # Built-in helpers
        if fname == "len" and len(expr.args) == 1:
            arg = expr.args[0]
            if isinstance(arg, Var) and arg.name in self._frame.array_lengths:
                self._emit_load_imm(self._frame.array_lengths[arg.name], f"len({arg.name})")
                return
            self._externs.add("strlen")
            self._emit_call_with_exprs("strlen", [arg])
            return
        if fname in ("int", "float", "bool") and len(expr.args) == 1:
            if self._expr_type(expr.args[0]) == STRING_TYPE and fname == "int":
                self._externs.add("atol")
                self._emit_call_with_exprs("atol", [expr.args[0]])
                return
            self._emit_expr(expr.args[0])
            return
        if fname == "str" and len(expr.args) == 1:
            self._emit_expr(expr.args[0])
            return
        if fname == "abs" and len(expr.args) == 1:
            self._emit_expr(expr.args[0])
            pos_lbl = self._next_label("L_abs_pos")
            if self.target == "asm_x86_64":
                self._emit_inst("test rax, rax")
                self._emit_inst(f"jns {pos_lbl}")
                self._emit_inst("neg rax")
            elif self.target == "asm_arm64":
                self._emit_inst("cmp x0, #0")
                self._emit_inst(f"b.ge {pos_lbl}")
                self._emit_inst("neg x0, x0")
            elif self.target == "asm_riscv64":
                self._emit_inst(f"bgez a0, {pos_lbl}")
                self._emit_inst("neg a0, a0")
            elif self.target == "asm_x86":
                self._emit_inst("test eax, eax")
                self._emit_inst(f"jns {pos_lbl}")
                self._emit_inst("neg eax")
            elif self.target == "asm_mips":
                self._emit_inst(f"bgez $v0, {pos_lbl}")
                self._emit_inst("subu $v0, $zero, $v0")
            self._emit(f"{pos_lbl}:")
            return
        if fname in ("min", "max") and len(expr.args) == 2:
            self._emit_expr(expr.args[0])
            self._emit_push_acc()
            self._emit_expr(expr.args[1])
            self._emit_pop_to_scratch()  # left in rcx / x1 / t0 / ecx / $t0; right in ACC
            keep_lbl = self._next_label(f"L_{fname}_keep")
            if self.target == "asm_x86_64":
                self._emit_inst("cmp rcx, rax")
                self._emit_inst(f"{'jge' if fname == 'min' else 'jle'} {keep_lbl}")
                self._emit_inst("mov rax, rcx")
            elif self.target == "asm_arm64":
                self._emit_inst("cmp x1, x0")
                self._emit_inst(f"csel x0, x1, x0, {'lt' if fname == 'min' else 'gt'}")
                return
            elif self.target == "asm_riscv64":
                self._emit_inst(f"{'bge' if fname == 'min' else 'ble'} t0, a0, {keep_lbl}")
                self._emit_inst("mv a0, t0")
            elif self.target == "asm_x86":
                self._emit_inst("cmp ecx, eax")
                self._emit_inst(f"{'jge' if fname == 'min' else 'jle'} {keep_lbl}")
                self._emit_inst("mov eax, ecx")
            elif self.target == "asm_mips":
                if fname == "min":
                    self._emit_inst("slt $t1, $t0, $v0")
                    self._emit_inst(f"beq $t1, $zero, {keep_lbl}")
                else:
                    self._emit_inst("slt $t1, $v0, $t0")
                    self._emit_inst(f"beq $t1, $zero, {keep_lbl}")
                self._emit_inst("move $v0, $t0")
            self._emit(f"{keep_lbl}:")
            return
        if fname == "pow" and len(expr.args) == 2:
            self._uses_pow_helper = True
            self._emit_call_with_exprs("__vops_ipow", expr.args)
            return
        if fname in ("sqrt", "floor", "ceil") and len(expr.args) == 1:
            self._externs.add(fname)
            self._emit_call_with_exprs(fname, expr.args)
            return
        if fname == "input":
            if self.target == "asm_mips":
                self._emit_inst("li $v0, 5", "syscall 5: read_int")
                self._emit_inst("syscall")
                return
            self._externs.add("scanf")
            tmp = self._frame.alloc_temp("input_val")
            fmt_lbl = self._intern_string(self.isa.int_fmt)
            self._emit_call_with_exprs(
                "scanf", [_LabelAddrExpr(fmt_lbl), _SlotAddrExpr(tmp, "input")], is_variadic=True
            )
            self._emit_load_slot(tmp)
            return
        if fname in self._class_layouts:
            self._emit_new_obj(NewObj(fname, expr.args))
            return

        sym = self._sym_func(fname)
        known_funcs = {self._sym_func(f.name) for f in self.program.functions} | {
            f.name for f in self._lambda_defs
        }
        if sym not in known_funcs:
            self._externs.add(sym)
        self._emit_call_with_exprs(sym, expr.args)

    def _emit_method_call(self, expr: MethodCall) -> None:
        # Math.* / math.* helpers
        if isinstance(expr.target, Var) and expr.target.name.lower() == "math":
            self._emit_call(Call(expr.method, expr.args))
            return
        # Static constructor pattern (e.g. Rust `Counter::new(...)`)
        if (
            isinstance(expr.target, Var)
            and expr.target.name in self._class_layouts
            and expr.method == "new"
        ):
            self._emit_new_obj(NewObj(expr.target.name, expr.args))
            return
        # Class method call
        target_t = self._expr_type(expr.target)
        if isinstance(target_t, ClassType) and target_t.name in self._class_layouts:
            sym = f"{_sanitize_symbol(target_t.name)}_{_sanitize_symbol(expr.method)}"
            self._emit_call_with_exprs(sym, [expr.target, *expr.args])
            return
        # String/list method lowering
        if expr.method in ("startswith", "startsWith", "endswith", "endsWith", "includes", "contains"):
            self._externs.add("strstr")
            arg0 = expr.args[0] if expr.args else Literal("")
            self._emit_call_with_exprs("strstr", [expr.target, arg0])
            self._emit_to_bool()
            return
        if expr.method in ("strip", "trim", "lower", "toLowerCase", "upper", "toUpperCase", "to_string"):
            self._emit_expr(expr.target)
            return
        if expr.method in ("append", "push", "add"):
            self._emit_comment(f"list.{expr.method}(...)")
            if expr.args:
                self._emit_expr(expr.args[0])
            return
        # Fallback external helper call
        sym = _sanitize_symbol(expr.method)
        self._externs.add(sym)
        self._emit_call_with_exprs(sym, [expr.target, *expr.args])

    def _emit_new_obj(self, expr: NewObj) -> None:
        size = self._class_sizes.get(expr.class_name, self.isa.word_size)
        obj_slot = self._frame.alloc_temp(f"new_{expr.class_name}")
        if self.target == "asm_mips":
            self._emit_inst(f"li $a0, {size}", f"sbrk {size}B for {expr.class_name}")
            self._emit_inst("li $v0, 9", "syscall 9: sbrk heap alloc")
            self._emit_inst("syscall")
            self._emit_store_slot(obj_slot, f"alloc {expr.class_name} ({size}B)")
        else:
            self._externs.add("malloc")
            self._emit_call_with_exprs("malloc", [Literal(size)])
            self._emit_store_slot(obj_slot, f"alloc {expr.class_name} ({size}B)")
        if expr.class_name in self._class_layouts:
            ctor_sym = f"{_sanitize_symbol(expr.class_name)}_init"
            self._emit_call_with_exprs(
                ctor_sym, [_SlotLoadExpr(obj_slot, "self"), *expr.args]
            )
        self._emit_load_slot(obj_slot, f"return {expr.class_name} ptr")

    def _resolve_field_offset(self, attr: Attr) -> int:
        t = self._expr_type(attr.target)
        if isinstance(t, ClassType) and t.name in self._class_layouts:
            return self._class_layouts[t.name].get(attr.name, 0)
        if self._current_class and self._current_class in self._class_layouts:
            return self._class_layouts[self._current_class].get(attr.name, 0)
        for layout in self._class_layouts.values():
            if attr.name in layout:
                return layout[attr.name]
        return 0

    def _emit_attr_load(self, attr: Attr) -> None:
        # Enum access: Color.RED -> immediate integer
        if isinstance(attr.target, Var) and (attr.target.name, attr.name) in self._enum_values:
            val = self._enum_values[(attr.target.name, attr.name)]
            self._emit_load_imm(val, f"{attr.target.name}.{attr.name}")
            return
        if attr.name == "length" and isinstance(attr.target, Var):
            if attr.target.name in self._frame.array_lengths:
                self._emit_load_imm(self._frame.array_lengths[attr.target.name], f"{attr.target.name}.length")
                return
        field_off = self._resolve_field_offset(attr)
        self._emit_expr(attr.target)
        if self.target == "asm_x86_64":
            self._emit_inst(f"mov rax, [rax + {field_off}]", f".{attr.name}")
        elif self.target == "asm_arm64":
            self._emit_inst(f"ldr x0, [x0, #{field_off}]", f".{attr.name}")
        elif self.target == "asm_riscv64":
            self._emit_inst(f"ld a0, {field_off}(a0)", f".{attr.name}")
        elif self.target == "asm_x86":
            self._emit_inst(f"mov eax, [eax + {field_off}]", f".{attr.name}")
        elif self.target == "asm_mips":
            self._emit_inst(f"lw $v0, {field_off}($v0)", f".{attr.name}")

    def _emit_index_load(self, expr: Index) -> None:
        self._emit_expr(expr.target)
        self._emit_push_acc()
        self._emit_expr(expr.index)
        self._emit_pop_to_scratch()  # base in rcx / x1 / t0 / ecx / $t0; index in ACC
        ws = self.isa.word_size
        if self.target == "asm_x86_64":
            self._emit_inst(f"mov rax, [rcx + rax*{ws}]", "arr[i]")
        elif self.target == "asm_arm64":
            self._emit_inst("ldr x0, [x1, x0, lsl #3]", "arr[i]")
        elif self.target == "asm_riscv64":
            self._emit_inst("slli a0, a0, 3")
            self._emit_inst("add t0, t0, a0")
            self._emit_inst("ld a0, 0(t0)", "arr[i]")
        elif self.target == "asm_x86":
            self._emit_inst(f"mov eax, [ecx + eax*{ws}]", "arr[i]")
        elif self.target == "asm_mips":
            self._emit_inst("sll $v0, $v0, 2")
            self._emit_inst("add $t0, $t0, $v0")
            self._emit_inst("lw $v0, 0($t0)", "arr[i]")

    # ------------------------------------------------------------------
    # Built-in integer exponentiation helper (__vops_ipow)
    # ------------------------------------------------------------------

    def _emit_pow_helper(self) -> str:
        if self.target == "asm_mips":
            return "\n".join(
                [
                    "# Helper: __vops_ipow(base=$a0, exp=$a1) -> $v0",
                    "__vops_ipow:",
                    "    li $v0, 1",
                    "L_ipow_loop:",
                    "    blez $a1, L_ipow_done",
                    "    mul $v0, $v0, $a0",
                    "    addi $a1, $a1, -1",
                    "    j L_ipow_loop",
                    "L_ipow_done:",
                    "    jr $ra",
                ]
            )
        if self.target == "asm_x86_64":
            return "\n".join(
                [
                    "; Helper: __vops_ipow(base=rdi, exp=rsi) -> rax",
                    "__vops_ipow:",
                    "    mov rax, 1",
                    ".L_ipow_loop:",
                    "    test rsi, rsi",
                    "    jle .L_ipow_done",
                    "    imul rax, rdi",
                    "    dec rsi",
                    "    jmp .L_ipow_loop",
                    ".L_ipow_done:",
                    "    ret",
                ]
            )
        if self.target == "asm_arm64":
            return "\n".join(
                [
                    "// Helper: __vops_ipow(base=x0, exp=x1) -> x0",
                    "__vops_ipow:",
                    "    mov x2, x0",
                    "    mov x0, #1",
                    ".L_ipow_loop:",
                    "    cmp x1, #0",
                    "    b.le .L_ipow_done",
                    "    mul x0, x0, x2",
                    "    sub x1, x1, #1",
                    "    b .L_ipow_loop",
                    ".L_ipow_done:",
                    "    ret",
                ]
            )
        if self.target == "asm_riscv64":
            return "\n".join(
                [
                    "# Helper: __vops_ipow(base=a0, exp=a1) -> a0",
                    "__vops_ipow:",
                    "    mv t0, a0",
                    "    li a0, 1",
                    ".L_ipow_loop:",
                    "    blez a1, .L_ipow_done",
                    "    mul a0, a0, t0",
                    "    addi a1, a1, -1",
                    "    j .L_ipow_loop",
                    ".L_ipow_done:",
                    "    ret",
                ]
            )
        return "\n".join(
            [
                "; Helper: __vops_ipow(base=[esp+4], exp=[esp+8]) -> eax",
                "__vops_ipow:",
                "    mov ecx, [esp + 4]",
                "    mov edx, [esp + 8]",
                "    mov eax, 1",
                ".L_ipow_loop:",
                "    test edx, edx",
                "    jle .L_ipow_done",
                "    imul eax, ecx",
                "    dec edx",
                "    jmp .L_ipow_loop",
                ".L_ipow_done:",
                "    ret",
            ]
        )

    # ------------------------------------------------------------------
    # Full Assembly Document Assembly (.rodata + .data + .text)
    # ------------------------------------------------------------------

    def _assemble_document(self, func_blocks: list[str]) -> str:
        c = self.isa.comment_prefix
        src_name = SOURCE_LANGUAGES.get(self.source_language, self.source_language)
        header = [
            f"{c} ======================================================================",
            f"{c} Generated by VietOps Code Converter (Many-to-N IR -> Assembly)",
            f"{c} Source : {src_name}",
            f"{c} Target : {self.isa.display_name} ({self.isa.arch_label})",
            f"{c} ABI    : {self.isa.abi_label} | {self.isa.syntax_label}",
            f"{c} Build  : {self.isa.build_hint}",
            f"{c} ======================================================================",
            "",
        ]

        sections: list[str] = ["\n".join(header)]

        if self.target in ("asm_x86_64", "asm_x86"):
            if self.target == "asm_x86_64":
                sections.append("default rel\n")
            if self._externs:
                ext_lines = [f"extern {sym}" for sym in sorted(self._externs)]
                sections.append("\n".join(ext_lines) + "\n")
            if self._enum_values:
                enum_lines = [f"{c} Enum constants"] + [
                    f"{_sanitize_symbol(en)}_{_sanitize_symbol(mn)} equ {val}"
                    for (en, mn), val in self._enum_values.items()
                ]
                sections.append("\n".join(enum_lines) + "\n")
            if self._string_order or self._float_order:
                ro = ["section .rodata"]
                for lbl, text in self._string_order:
                    ro.append(f"    {lbl}: db {_nasm_string_bytes(text)}")
                for lbl, fval in self._float_order:
                    if not math.isfinite(fval):
                        fval = 0.0
                    ro.append(f"    {lbl}: dq {fval!r}")
                sections.append("\n".join(ro) + "\n")
            text_sec = ["section .text", "    global main", ""]
            text_sec.extend(block + "\n" for block in func_blocks)
            sections.append("\n".join(text_sec))
        elif self.target == "asm_mips":
            # MIPS32 (MARS / QtSPIM compatible: .data with .asciiz, .eqv, .text, .globl main)
            if self._enum_values:
                enum_lines = [f"{c} Enum constants"] + [
                    f".eqv {_sanitize_symbol(en)}_{_sanitize_symbol(mn)} {val}"
                    for (en, mn), val in self._enum_values.items()
                ]
                sections.append("\n".join(enum_lines) + "\n")
            if self._string_order or self._float_order:
                data_sec = [".data"]
                for lbl, text in self._string_order:
                    data_sec.append(f'{lbl}: .asciiz "{_gas_escape(text)}"')
                if self._float_order:
                    data_sec.append("    .align 3")
                    for lbl, fval in self._float_order:
                        if not math.isfinite(fval):
                            fval = 0.0
                        data_sec.append(f"{lbl}: .double {fval!r}")
                sections.append("\n".join(data_sec) + "\n")
            text_sec = [".text", "    .globl main", ""]
            text_sec.extend(block + "\n" for block in func_blocks)
            sections.append("\n".join(text_sec))
        else:
            # GNU GAS (ARM64 / RISC-V 64)
            if self._enum_values:
                enum_lines = [f"{c} Enum constants"] + [
                    f".equ {_sanitize_symbol(en)}_{_sanitize_symbol(mn)}, {val}"
                    for (en, mn), val in self._enum_values.items()
                ]
                sections.append("\n".join(enum_lines) + "\n")
            if self._string_order or self._float_order:
                ro = [".section .rodata"]
                for lbl, text in self._string_order:
                    ro.append(f'{lbl}:\n    .asciz "{_gas_escape(text)}"')
                if self._float_order:
                    ro.append("    .balign 8")
                    for lbl, fval in self._float_order:
                        if not math.isfinite(fval):
                            fval = 0.0
                        ro.append(f"{lbl}:\n    .double {fval!r}")
                sections.append("\n".join(ro) + "\n")
            globl = ".global main" if self.target == "asm_arm64" else ".globl main"
            text_sec = [".text", f"    {globl}", ""]
            text_sec.extend(block + "\n" for block in func_blocks)
            sections.append("\n".join(text_sec))

        return "\n".join(sections).rstrip() + "\n"


# Internal synthetic expressions used solely inside AssemblyCodeGenerator
class _LabelAddrExpr(Expr):
    def __init__(self, label: str) -> None:
        super().__init__()
        self.label = label


class _SlotAddrExpr(Expr):
    def __init__(self, offset: int, name: str) -> None:
        super().__init__()
        self.offset = offset
        self.name = name


class _SlotLoadExpr(Expr):
    def __init__(self, offset: int, name: str) -> None:
        super().__init__()
        self.offset = offset
        self.name = name


class _NoOpExpr(Expr):
    pass
