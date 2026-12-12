"""Formatter for Lattice (SPEC §12). Original work by SLRB Labs.

AST pretty-printer: 4-space indent, one blank line between top-level
items, spaces around binary operators, trailing newline, sorted `use`
lines. Idempotent: fmt(fmt(x)) == fmt(x). Parenthesization is
precedence-aware, so re-parsing formatted output yields the same AST
(modulo spans): fmt never changes what a program or contract means.
"""

from __future__ import annotations

from .ast_nodes import (
    Assign, BinOp, BoolLit, Call, Contract, EnumDef, EnumLit, ErrExpr,
    ExprStmt, Field, FnDef, For, Ident, If, ImplDef, Index, IntLit, Let,
    ListLit, MapLit, Match, MatchArm, MatchExpr, MethodCall, NoneExpr,
    OkExpr, Program, Return, SomeExpr, StrLit, StructDef, StructLit,
    UnaryOp, UnsafeBlock, Use, While,
)


def _escape_str(value: str) -> str:
    return (value.replace("\\", "\\\\").replace('"', '\\"')
            .replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r"))


# Binary-operator precedence (higher binds tighter; every binary operator
# is left-associative). This must mirror parser._PRECEDENCE — a test
# guards against drift. Unary operators bind tighter than every binary
# operator (the parser's parse_unary operand is never a bare BinOp), and
# postfix field/method/index binds tightest (its receiver is a primary).
_BINOP_PRECEDENCE = {
    "||": 1, "&&": 2,
    "==": 3, "!=": 3,
    "<": 4, "<=": 4, ">": 4, ">=": 4,
    "+": 5, "-": 5,
    "*": 6, "/": 6, "%": 6,
    "..": 7,
}
_UNARY_PRECEDENCE = 8
_POSTFIX_PRECEDENCE = 9


def _binding_precedence(node) -> int:
    """How tightly node's outermost construct binds as a sub-expression."""
    if isinstance(node, BinOp):
        return _BINOP_PRECEDENCE[node.op]
    if isinstance(node, UnaryOp):
        return _UNARY_PRECEDENCE
    # Atoms, calls, literals, match/struct expressions: primary-level,
    # safe bare in any operand or receiver position.
    return _POSTFIX_PRECEDENCE


def _format_child(node, min_precedence: int) -> str:
    """Format a sub-expression, parenthesizing it when dropping the
    parentheses would re-parse to a different AST."""
    text = format_expr(node)
    if _binding_precedence(node) < min_precedence:
        return f"({text})"
    return text


def format_expr(node) -> str:
    if isinstance(node, IntLit):
        return str(node.value)
    if isinstance(node, StrLit):
        return f'"{_escape_str(node.value)}"'
    if isinstance(node, BoolLit):
        return "true" if node.value else "false"
    if isinstance(node, ListLit):
        return "[" + ", ".join(format_expr(e) for e in node.elements) + "]"
    if isinstance(node, MapLit):
        inner = ", ".join(
            f"{format_expr(k)}: {format_expr(v)}" for k, v in node.entries)
        return "{" + inner + "}"
    if isinstance(node, Ident):
        return node.name
    if isinstance(node, Call):
        return f"{node.callee}({', '.join(format_expr(a) for a in node.args)})"
    if isinstance(node, MethodCall):
        receiver = _format_child(node.receiver, _POSTFIX_PRECEDENCE)
        return (f"{receiver}.{node.name}"
                f"({', '.join(format_expr(a) for a in node.args)})")
    if isinstance(node, Field):
        receiver = _format_child(node.receiver, _POSTFIX_PRECEDENCE)
        return f"{receiver}.{node.name}"
    if isinstance(node, Index):
        receiver = _format_child(node.receiver, _POSTFIX_PRECEDENCE)
        return f"{receiver}[{format_expr(node.index)}]"
    if isinstance(node, BinOp):
        prec = _BINOP_PRECEDENCE[node.op]
        # Left child: equal precedence re-parses identically (left
        # associativity), so only a looser child needs parentheses.
        # Right child: equal precedence would regroup to the left
        # (a - (b - c) is not a - b - c), so it needs them too.
        left = _format_child(node.left, prec)
        right = _format_child(node.right, prec + 1)
        return f"{left} {node.op} {right}"
    if isinstance(node, UnaryOp):
        operand = _format_child(node.operand, _UNARY_PRECEDENCE)
        if node.op == "&mut":
            return f"&mut {operand}"
        if node.op == "&" and isinstance(node.operand, UnaryOp) \
                and node.operand.op in ("&", "&mut"):
            # "&" + "&a" would lex as the "&&" operator.
            return f"& {operand}"
        return f"{node.op}{operand}"
    if isinstance(node, StructLit):
        inner = ", ".join(f"{k}: {format_expr(v)}" for k, v in node.fields)
        return f"{node.name} {{ {inner} }}" if inner else f"{node.name} {{}}"
    if isinstance(node, EnumLit):
        args = ", ".join(format_expr(a) for a in node.args)
        prefix = f"{node.enum_name}::" if node.enum_name else ""
        return f"{prefix}{node.variant}({args})"
    if isinstance(node, SomeExpr):
        return f"Some({format_expr(node.value)})"
    if isinstance(node, NoneExpr):
        return "None"
    if isinstance(node, OkExpr):
        return f"Ok({format_expr(node.value)})"
    if isinstance(node, ErrExpr):
        return f"Err({format_expr(node.value)})"
    if isinstance(node, MatchExpr):
        return _format_match(node.subject, node.arms, indent=0)
    raise TypeError(f"cannot format expression node {type(node).__name__}")


def _format_match(subject, arms: list, indent: int) -> str:
    pad = "    " * indent
    inner_pad = "    " * (indent + 1)
    lines = [f"match {format_expr(subject)} {{"]
    for arm in arms:
        lines.append(f"{inner_pad}{_format_arm(arm, indent + 1)},")
    lines.append(f"{pad}}}")
    return "\n".join(lines)


def _format_arm(arm: MatchArm, indent: int) -> str:
    if arm.body_expr is not None:
        return f"{arm.pattern} => {format_expr(arm.body_expr)}"
    # Block body.
    pad = "    " * indent
    inner = "\n".join(format_stmt(s, indent + 1) for s in arm.body_stmts)
    if inner:
        return f"{arm.pattern} => {{\n{inner}\n{pad}}}"
    return f"{arm.pattern} => {{}}"


def format_stmt(node, indent: int) -> str:
    pad = "    " * indent
    if isinstance(node, Let):
        mut = "mut " if node.mutable else ""
        typ = f": {node.type}" if node.type else ""
        return f"{pad}let {mut}{node.name}{typ} = {format_expr(node.value)}"
    if isinstance(node, Assign):
        return f"{pad}{format_expr(node.target)} {node.op} {format_expr(node.value)}"
    if isinstance(node, If):
        text = f"{pad}if {format_expr(node.cond)} {{\n"
        text += "\n".join(format_stmt(s, indent + 1) for s in node.then_body)
        text += f"\n{pad}}}"
        if node.else_body:
            if len(node.else_body) == 1 and isinstance(node.else_body[0], If):
                nested = format_stmt(node.else_body[0], indent)
                text += f" else {nested[len(pad):]}"
            else:
                text += f" else {{\n"
                text += "\n".join(format_stmt(s, indent + 1) for s in node.else_body)
                text += f"\n{pad}}}"
        return text
    if isinstance(node, While):
        dec = f" decreases {format_expr(node.decreases)}" if node.decreases else ""
        text = f"{pad}while {format_expr(node.cond)}{dec} {{\n"
        text += "\n".join(format_stmt(s, indent + 1) for s in node.body)
        text += f"\n{pad}}}"
        return text
    if isinstance(node, For):
        text = f"{pad}for {node.var} in {format_expr(node.iterable)} {{\n"
        text += "\n".join(format_stmt(s, indent + 1) for s in node.body)
        text += f"\n{pad}}}"
        return text
    if isinstance(node, Return):
        if node.value is None:
            return f"{pad}return"
        return f"{pad}return {format_expr(node.value)}"
    if isinstance(node, ExprStmt):
        return f"{pad}{format_expr(node.expr)}"
    if isinstance(node, Match):
        return pad + _format_match(node.subject, node.arms, indent)
    if isinstance(node, UnsafeBlock):
        text = f"{pad}unsafe {{\n"
        text += "\n".join(format_stmt(s, indent + 1) for s in node.body)
        text += f"\n{pad}}}"
        return text
    raise TypeError(f"cannot format statement node {type(node).__name__}")


def _format_block(stmts: list, indent: int) -> str:
    if not stmts:
        return ""
    return "\n".join(format_stmt(s, indent) for s in stmts)


def format_fn(fn: FnDef) -> str:
    pub = "pub " if fn.is_pub else ""
    params = ", ".join(f"{p.name}: {p.type}" for p in fn.params)
    header = f"{pub}fn {fn.name}({params})"
    if fn.ret_type:
        header += f" -> {fn.ret_type}"
    if fn.effects:
        header += " effects { " + ", ".join(fn.effects) + " }"
    if fn.contract_name:
        header += f" contract {fn.contract_name}"
    if fn.decreases is not None:
        header += f" decreases {format_expr(fn.decreases)}"
    body = _format_block(fn.body, 1)
    if body:
        return f"{header} {{\n{body}\n}}"
    return f"{header} {{}}"


def format_top_level(item) -> str:
    if isinstance(item, Use):
        return f"use {item.path};"
    if isinstance(item, Contract):
        lines = [f"contract {item.name} {{"]
        if item.requires is not None:
            lines.append(f"    requires {format_expr(item.requires)}")
        if item.ensures is not None:
            lines.append(f"    ensures {format_expr(item.ensures)}")
        if item.terminates is not None:
            lines.append(f"    terminates decreases {format_expr(item.terminates)}")
        if item.effects:
            lines.append("    effects { " + ", ".join(item.effects) + " }")
        lines.append("}")
        return "\n".join(lines)
    if isinstance(item, FnDef):
        return format_fn(item)
    if isinstance(item, StructDef):
        fields = ", ".join(f"{n}: {t}" for n, t in item.fields)
        return f"struct {item.name} {{ {fields} }}" if fields else f"struct {item.name} {{}}"
    if isinstance(item, EnumDef):
        parts = []
        for name, types in item.variants:
            if types:
                parts.append(f"{name}({', '.join(types)})")
            else:
                parts.append(name)
        inner = ", ".join(parts)
        return f"enum {item.name} {{ {inner} }}" if inner else f"enum {item.name} {{}}"
    if isinstance(item, ImplDef):
        of = f" of {item.contract_name}" if item.contract_name else ""
        lines = [f"impl {item.name}{of} {{"]
        for method in item.methods:
            lines.append(format_fn(method))
        lines.append("}")
        return "\n".join(lines)
    raise TypeError(f"cannot format top-level node {type(item).__name__}")


def format_program(program: Program) -> str:
    """Format a whole program. Always ends with exactly one trailing newline."""
    uses = sorted(
        (it for it in program.items if isinstance(it, Use)),
        key=lambda u: u.path,
    )
    others = [it for it in program.items if not isinstance(it, Use)]
    ordered = list(uses) + others
    parts = [format_top_level(it) for it in ordered]
    if not parts:
        return ""
    return "\n\n".join(parts) + "\n"


def format_source(source: str, filename: str = "<unknown>") -> str:
    """Parse then format source text."""
    from .parser import parse_source

    return format_program(parse_source(source, filename))
