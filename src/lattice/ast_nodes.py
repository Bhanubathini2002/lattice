"""AST nodes for Lattice (SPEC §2-6). Original work by SLRB Labs.

Every node carries a Span (file, line, col, end_line, end_col) so
diagnostics can point at the exact source location.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Span:
    file: str = "<unknown>"
    line: int = 1
    col: int = 1
    end_line: int = 1
    end_col: int = 1

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.file}:{self.line}:{self.col}"


def _span(file: str = "<unknown>", line: int = 1, col: int = 1) -> Span:
    return Span(file=file, line=line, col=col, end_line=line, end_col=col)


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

@dataclass
class Node:
    span: Span = field(default_factory=Span)


# ---------------------------------------------------------------------------
# Top-level declarations
# ---------------------------------------------------------------------------

@dataclass
class Program(Node):
    items: list = field(default_factory=list)


@dataclass
class Use(Node):
    path: str = ""  # e.g. "std::sort"


@dataclass
class Contract(Node):
    name: str = ""
    requires: object = None   # Expr | None
    ensures: object = None    # Expr | None
    terminates: object = None  # Expr | None (decreases metric)
    effects: list = field(default_factory=list)


@dataclass
class Param(Node):
    name: str = ""
    type: str = ""


@dataclass
class FnDef(Node):
    name: str = ""
    params: list = field(default_factory=list)  # list[Param]
    ret_type: str | None = None
    effects: list = field(default_factory=list)
    contract_name: str | None = None
    decreases: object = None  # Expr | None
    body: list = field(default_factory=list)  # list[Stmt]
    is_pub: bool = False


@dataclass
class StructDef(Node):
    name: str = ""
    fields: list = field(default_factory=list)  # list[tuple[str, str]]


@dataclass
class EnumDef(Node):
    name: str = ""
    variants: list = field(default_factory=list)  # list[tuple[str, list[str]]]


@dataclass
class ImplDef(Node):
    name: str = ""
    contract_name: str = ""
    methods: list = field(default_factory=list)  # list[FnDef]


# ---------------------------------------------------------------------------
# Statements
# ---------------------------------------------------------------------------

@dataclass
class Let(Node):
    name: str = ""
    mutable: bool = False
    type: str | None = None
    value: object = None  # Expr


@dataclass
class Assign(Node):
    target: object = None  # Expr (Ident | Field | Index)
    op: str = "="  # "=", "+=", "-="
    value: object = None  # Expr


@dataclass
class If(Node):
    cond: object = None
    then_body: list = field(default_factory=list)
    else_body: list = field(default_factory=list)  # [] = no else


@dataclass
class While(Node):
    cond: object = None
    decreases: object = None  # Expr | None
    body: list = field(default_factory=list)


@dataclass
class For(Node):
    var: str = ""
    iterable: object = None  # Expr
    body: list = field(default_factory=list)


@dataclass
class Return(Node):
    value: object = None  # Expr | None


@dataclass
class ExprStmt(Node):
    expr: object = None


@dataclass
class MatchArm(Node):
    pattern: str = "_"
    bindings: list = field(default_factory=list)  # bound identifier names
    body_expr: object = None  # Expr | None
    body_stmts: list = field(default_factory=list)


@dataclass
class Match(Node):
    subject: object = None
    arms: list = field(default_factory=list)  # list[MatchArm]


@dataclass
class UnsafeBlock(Node):
    body: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------

@dataclass
class IntLit(Node):
    value: int = 0


@dataclass
class StrLit(Node):
    value: str = ""


@dataclass
class BoolLit(Node):
    value: bool = False


@dataclass
class ListLit(Node):
    elements: list = field(default_factory=list)


@dataclass
class MapLit(Node):
    entries: list = field(default_factory=list)  # list[tuple[Expr, Expr]]


@dataclass
class Ident(Node):
    name: str = ""


@dataclass
class Call(Node):
    callee: str = ""  # may be "std::sort::foo" (qualified)
    args: list = field(default_factory=list)


@dataclass
class MethodCall(Node):
    receiver: object = None
    name: str = ""
    args: list = field(default_factory=list)


@dataclass
class Field(Node):
    receiver: object = None
    name: str = ""


@dataclass
class Index(Node):
    receiver: object = None
    index: object = None


@dataclass
class BinOp(Node):
    op: str = ""
    left: object = None
    right: object = None


@dataclass
class UnaryOp(Node):
    op: str = ""
    operand: object = None


@dataclass
class StructLit(Node):
    name: str = ""
    fields: list = field(default_factory=list)  # list[tuple[str, Expr]]


@dataclass
class EnumLit(Node):
    enum_name: str | None = None  # e.g. "Shape" in Shape::Circle(3)
    variant: str = ""
    args: list = field(default_factory=list)


@dataclass
class SomeExpr(Node):
    value: object = None


@dataclass
class NoneExpr(Node):
    pass


@dataclass
class OkExpr(Node):
    value: object = None


@dataclass
class ErrExpr(Node):
    value: object = None


@dataclass
class MatchExpr(Node):
    subject: object = None
    arms: list = field(default_factory=list)  # list[MatchArm]
