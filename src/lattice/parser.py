"""Recursive-descent parser for Lattice (SPEC §4-6). Original work by SLRB Labs.

Produces the AST in ast_nodes. Syntax errors raise LatticeError with
code E1001 (lexical) / E1005 (parse) and an exact line/col.
"""

from __future__ import annotations

from .ast_nodes import (
    Assign, BinOp, BoolLit, Call, Contract, EnumDef, EnumLit, ErrExpr,
    ExprStmt, Field, FnDef, For, Ident, If, ImplDef, Index, IntLit, Let,
    ListLit, MapLit, Match, MatchArm, MatchExpr, MethodCall, NoneExpr,
    OkExpr, Param, Program, Return, SomeExpr, Span, StructDef, StructLit,
    StrLit, UnaryOp, UnsafeBlock, Use, While,
)
from .lexer import LatticeError, Token, tokenize

# Precedence levels (higher binds tighter).
_PRECEDENCE = {
    "||": 1, "&&": 2,
    "==": 3, "!=": 3,
    "<": 4, "<=": 4, ">": 4, ">=": 4,
    "+": 5, "-": 5,
    "*": 6, "/": 6, "%": 6,
    "..": 7,
}


class Parser:
    def __init__(self, tokens: list[Token], filename: str = "<unknown>"):
        self.tokens = tokens
        self.pos = 0
        self.filename = filename

    # -- token helpers ---------------------------------------------------
    def peek(self, offset: int = 0) -> Token:
        idx = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[idx]

    def next(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def at_op(self, op: str) -> bool:
        t = self.peek()
        return t.kind == "OP" and t.value == op

    def at_kw(self, kw: str) -> bool:
        t = self.peek()
        return t.kind == "KEYWORD" and t.value == kw

    def at_eof(self) -> bool:
        return self.peek().kind == "EOF"

    def expect_op(self, op: str) -> Token:
        if not self.at_op(op):
            t = self.peek()
            raise LatticeError("E1005", t.span.line, t.span.col,
                               f"expected '{op}' but found {t.value!r}", self.filename)
        return self.next()

    def expect_kw(self, kw: str) -> Token:
        if not self.at_kw(kw):
            t = self.peek()
            raise LatticeError("E1005", t.span.line, t.span.col,
                               f"expected '{kw}' but found {t.value!r}", self.filename)
        return self.next()

    def expect_ident(self) -> Token:
        t = self.peek()
        if t.kind != "IDENT":
            raise LatticeError("E1005", t.span.line, t.span.col,
                               f"expected identifier but found {t.value!r}", self.filename)
        return self.next()

    def accept_op(self, op: str) -> Token | None:
        if self.at_op(op):
            return self.next()
        return None

    def accept_kw(self, kw: str) -> Token | None:
        if self.at_kw(kw):
            return self.next()
        return None

    def skip_semis(self) -> None:
        while self.at_op(";"):
            self.next()

    # -- program ---------------------------------------------------------
    def parse_program(self) -> Program:
        items: list = []
        start = self.peek().span
        while not self.at_eof():
            self.skip_semis()
            if self.at_eof():
                break
            items.append(self.parse_top_level())
            self.skip_semis()
        return Program(span=start, items=items)

    def parse_top_level(self):
        is_pub = bool(self.accept_kw("pub"))
        if self.at_kw("use"):
            return self.parse_use()
        if self.at_kw("contract"):
            return self.parse_contract()
        if self.at_kw("fn"):
            fn = self.parse_fn()
            fn.is_pub = is_pub or fn.is_pub
            return fn
        if self.at_kw("struct"):
            return self.parse_struct()
        if self.at_kw("enum"):
            return self.parse_enum()
        if self.at_kw("impl"):
            return self.parse_impl()
        t = self.peek()
        raise LatticeError("E1005", t.span.line, t.span.col,
                           f"expected a top-level declaration but found {t.value!r}",
                           self.filename)

    def parse_use(self) -> Use:
        start = self.expect_kw("use")
        parts = [self.expect_ident().value]
        while self.at_op("::"):
            self.next()
            parts.append(self.expect_ident().value)
        self.accept_op(";")
        return Use(span=start.span, path="::".join(parts))

    def parse_contract(self) -> Contract:
        start = self.expect_kw("contract")
        name = self.expect_ident().value
        self.expect_op("{")
        contract = Contract(span=start.span, name=name)
        while not self.at_op("}"):
            if self.at_eof():
                t = self.peek()
                raise LatticeError("E1005", t.span.line, t.span.col,
                                   "unterminated contract block", self.filename)
            if self.at_kw("requires"):
                self.next()
                contract.requires = self.parse_expr()
            elif self.at_kw("ensures"):
                self.next()
                contract.ensures = self.parse_expr()
            elif self.at_kw("terminates"):
                self.next()
                self.expect_kw("decreases")
                contract.terminates = self.parse_expr()
            elif self.at_kw("effects"):
                self.next()
                contract.effects = self.parse_effects_block()
            else:
                t = self.peek()
                raise LatticeError("E1005", t.span.line, t.span.col,
                                   f"expected a contract clause but found {t.value!r}",
                                   self.filename)
            self.skip_semis()
        self.expect_op("}")
        return contract

    def parse_effects_block(self) -> list:
        self.expect_op("{")
        effects: list[str] = []
        while not self.at_op("}"):
            t = self.peek()
            if t.kind in ("IDENT", "KEYWORD"):
                effects.append(self.next().value)
            else:
                raise LatticeError("E1005", t.span.line, t.span.col,
                                   f"expected an effect name but found {t.value!r}",
                                   self.filename)
            self.accept_op(",")
        self.expect_op("}")
        return effects

    def parse_struct(self) -> StructDef:
        start = self.expect_kw("struct")
        name = self.expect_ident().value
        self.expect_op("{")
        fields: list[tuple[str, str]] = []
        while not self.at_op("}"):
            fname = self.expect_ident().value
            self.expect_op(":")
            ftype = self.parse_type()
            fields.append((fname, ftype))
            self.accept_op(",")
            self.skip_semis()
        self.expect_op("}")
        return StructDef(span=start.span, name=name, fields=fields)

    def parse_enum(self) -> EnumDef:
        start = self.expect_kw("enum")
        name = self.expect_ident().value
        self.expect_op("{")
        variants: list[tuple[str, list[str]]] = []
        while not self.at_op("}"):
            vname = self.expect_ident().value
            types: list[str] = []
            if self.at_op("("):
                self.next()
                while not self.at_op(")"):
                    types.append(self.parse_type())
                    self.accept_op(",")
                self.expect_op(")")
            variants.append((vname, types))
            self.accept_op(",")
            self.skip_semis()
        self.expect_op("}")
        return EnumDef(span=start.span, name=name, variants=variants)

    def parse_impl(self) -> ImplDef:
        start = self.expect_kw("impl")
        name = self.expect_ident().value
        contract_name = ""
        if self.accept_kw("of"):
            contract_name = self.expect_ident().value
        self.expect_op("{")
        methods: list[FnDef] = []
        while not self.at_op("}"):
            if self.at_eof():
                t = self.peek()
                raise LatticeError("E1005", t.span.line, t.span.col,
                                   "unterminated impl block", self.filename)
            is_pub = bool(self.accept_kw("pub"))
            fn = self.parse_fn()
            fn.is_pub = is_pub or fn.is_pub
            methods.append(fn)
            self.skip_semis()
        self.expect_op("}")
        return ImplDef(span=start.span, name=name,
                       contract_name=contract_name, methods=methods)

    # -- functions -------------------------------------------------------
    def parse_fn(self) -> FnDef:
        start = self.expect_kw("fn")
        name = self.expect_ident().value
        self.expect_op("(")
        params: list[Param] = []
        while not self.at_op(")"):
            pstart = self.peek().span
            pname = self.expect_ident().value
            self.expect_op(":")
            ptype = self.parse_type()
            params.append(Param(span=pstart, name=pname, type=ptype))
            self.accept_op(",")
        self.expect_op(")")
        ret_type: str | None = None
        if self.at_op("->"):
            self.next()
            ret_type = self.parse_type()
        effects: list[str] = []
        if self.at_kw("effects"):
            self.next()
            effects = self.parse_effects_block()
        contract_name: str | None = None
        if self.at_kw("contract"):
            self.next()
            contract_name = self.expect_ident().value
        decreases = None
        if self.at_kw("decreases"):
            self.next()
            decreases = self.parse_expr()
        body = self.parse_block()
        return FnDef(span=start.span, name=name, params=params,
                     ret_type=ret_type, effects=effects,
                     contract_name=contract_name, decreases=decreases,
                     body=body)

    def parse_type(self) -> str:
        """Parse a type and return its canonical string form."""
        if self.at_op("&"):
            self.next()
            mutable = bool(self.accept_kw("mut"))
            inner = self.parse_type()
            return f"&{'mut ' if mutable else ''}{inner}"
        t = self.peek()
        if t.kind not in ("IDENT", "KEYWORD"):
            raise LatticeError("E1005", t.span.line, t.span.col,
                               f"expected a type but found {t.value!r}", self.filename)
        base = self.next().value
        # Qualified names: std::sort etc. (types rarely, but accept).
        while self.at_op("::"):
            self.next()
            base += "::" + self.expect_ident().value
        if self.at_op("["):
            self.next()
            args = []
            while not self.at_op("]"):
                args.append(self.parse_type())
                self.accept_op(",")
            self.expect_op("]")
            return f"{base}[{', '.join(args)}]"
        return base

    # -- blocks / statements ---------------------------------------------
    def parse_block(self) -> list:
        self.expect_op("{")
        stmts: list = []
        while not self.at_op("}"):
            if self.at_eof():
                t = self.peek()
                raise LatticeError("E1005", t.span.line, t.span.col,
                                   "unterminated block", self.filename)
            self.skip_semis()
            if self.at_op("}"):
                break
            stmts.append(self.parse_stmt())
            self.skip_semis()
        self.expect_op("}")
        return stmts

    def parse_stmt(self):
        if self.at_kw("let"):
            return self.parse_let()
        if self.at_kw("if"):
            return self.parse_if()
        if self.at_kw("while"):
            return self.parse_while()
        if self.at_kw("for"):
            return self.parse_for()
        if self.at_kw("return"):
            start = self.next()
            value = None
            if not self.at_op("}") and not self.at_op(";") and not self.at_eof():
                # `return` followed by a statement-start keyword means bare
                # return. `match` is NOT in the list: it can start an
                # expression (SPEC §6: match as expression), so
                # `return match ...` parses the match as the return value.
                if not (self.peek().kind == "KEYWORD" and self.peek().value in
                        ("let", "if", "while", "for", "return", "unsafe")):
                    value = self.parse_expr()
            node = Return(span=start.span, value=value)
            self.accept_op(";")
            return node
        if self.at_kw("match"):
            return self.parse_match_stmt()
        if self.at_kw("unsafe"):
            start = self.next()
            body = self.parse_block()
            return UnsafeBlock(span=start.span, body=body)
        # Assignment / expression statement.
        expr = self.parse_expr()
        if self.peek().kind == "OP" and self.peek().value in ("=", "+=", "-="):
            op = self.next().value
            value = self.parse_expr()
            node = Assign(span=expr.span, target=expr, op=op, value=value)
            self.accept_op(";")
            return node
        node = ExprStmt(span=expr.span, expr=expr)
        self.accept_op(";")
        return node

    def parse_let(self) -> Let:
        start = self.expect_kw("let")
        mutable = bool(self.accept_kw("mut"))
        name = self.expect_ident().value
        typ: str | None = None
        if self.at_op(":"):
            self.next()
            typ = self.parse_type()
        self.expect_op("=")
        value = self.parse_expr()
        self.accept_op(";")
        return Let(span=start.span, name=name, mutable=mutable, type=typ, value=value)

    def parse_if(self) -> If:
        start = self.expect_kw("if")
        cond = self.parse_expr()
        then_body = self.parse_block()
        else_body: list = []
        if self.at_kw("else"):
            self.next()
            if self.at_kw("if"):
                else_body = [self.parse_if()]
            else:
                else_body = self.parse_block()
        return If(span=start.span, cond=cond, then_body=then_body, else_body=else_body)

    def parse_while(self) -> While:
        start = self.expect_kw("while")
        cond = self.parse_expr()
        decreases = None
        if self.at_kw("decreases"):
            self.next()
            decreases = self.parse_expr()
        body = self.parse_block()
        return While(span=start.span, cond=cond, decreases=decreases, body=body)

    def parse_for(self) -> For:
        start = self.expect_kw("for")
        var = self.expect_ident().value
        self.expect_kw("in")
        iterable = self.parse_expr()
        body = self.parse_block()
        return For(span=start.span, var=var, iterable=iterable, body=body)

    def parse_match_stmt(self) -> Match:
        start = self.expect_kw("match")
        subject = self.parse_expr()
        arms = self.parse_match_arms()
        return Match(span=start.span, subject=subject, arms=arms)

    def parse_match_arms(self) -> list:
        self.expect_op("{")
        arms: list[MatchArm] = []
        while not self.at_op("}"):
            if self.at_eof():
                t = self.peek()
                raise LatticeError("E1005", t.span.line, t.span.col,
                                   "unterminated match block", self.filename)
            self.skip_semis()
            if self.at_op("}"):
                break
            arm = self.parse_match_arm()
            arms.append(arm)
            self.accept_op(",")
            self.skip_semis()
        self.expect_op("}")
        return arms

    def parse_match_arm(self) -> MatchArm:
        start = self.peek().span
        pattern, bindings = self.parse_pattern()
        self.expect_op("=>")
        if self.at_op("{"):
            body_stmts = self.parse_block()
            return MatchArm(span=start, pattern=pattern, bindings=bindings,
                            body_expr=None, body_stmts=body_stmts)
        body_expr = self.parse_expr()
        return MatchArm(span=start, pattern=pattern, bindings=bindings,
                        body_expr=body_expr, body_stmts=[])

    def parse_pattern(self) -> tuple[str, list[str]]:
        """Parse one match pattern; returns (pattern text, bound names)."""
        t = self.peek()
        bindings: list[str] = []
        if t.kind == "OP" and t.value == "_":
            self.next()
            return "_", []
        if t.kind == "INT":
            self.next()
            return str(t.value), []
        if t.kind == "STRING":
            self.next()
            return f'"{t.value}"', []
        if t.kind == "KEYWORD" and t.value in ("true", "false"):
            self.next()
            return t.value, []
        if t.kind == "KEYWORD" and t.value in ("Some", "Ok", "Err"):
            name = self.next().value
            self.expect_op("(")
            inner, inner_bindings = self.parse_pattern()
            bindings.extend(inner_bindings)
            self.expect_op(")")
            return f"{name}({inner})", bindings
        if t.kind == "KEYWORD" and t.value == "None":
            self.next()
            return "None", []
        if t.kind == "IDENT":
            name = self.next().value
            # Variant pattern: Variant(args) — capitalized name + parens.
            if name[:1].isupper() and self.at_op("("):
                self.next()
                parts: list[str] = []
                while not self.at_op(")"):
                    p, b = self.parse_pattern()
                    parts.append(p)
                    bindings.extend(b)
                    self.accept_op(",")
                self.expect_op(")")
                return f"{name}({', '.join(parts)})", bindings
            if name[:1].isupper():
                return name, []
            bindings.append(name)
            return name, bindings
        raise LatticeError("E1005", t.span.line, t.span.col,
                           f"expected a match pattern but found {t.value!r}",
                           self.filename)

    # -- expressions -------------------------------------------------------
    def parse_expr(self, min_prec: int = 0):
        left = self.parse_unary()
        while True:
            t = self.peek()
            if t.kind != "OP" or t.value not in _PRECEDENCE:
                break
            prec = _PRECEDENCE[t.value]
            if prec < min_prec:
                break
            op = self.next().value
            right = self.parse_expr(prec + 1)
            left = BinOp(span=left.span, op=op, left=left, right=right)
        return left

    def parse_unary(self):
        t = self.peek()
        if t.kind == "OP" and t.value in ("!", "-"):
            self.next()
            operand = self.parse_unary()
            return UnaryOp(span=t.span, op=t.value, operand=operand)
        if t.kind == "OP" and t.value == "&":
            # Borrow expression: &x / &mut x.
            self.next()
            mutable = bool(self.accept_kw("mut"))
            operand = self.parse_unary()
            return UnaryOp(span=t.span, op="&mut" if mutable else "&",
                           operand=operand)
        return self.parse_postfix()

    def parse_postfix(self):
        expr = self.parse_primary()
        while True:
            if self.at_op("."):
                self.next()
                name = self.expect_ident().value
                if self.at_op("("):
                    args = self.parse_args()
                    expr = MethodCall(span=expr.span, receiver=expr, name=name, args=args)
                else:
                    expr = Field(span=expr.span, receiver=expr, name=name)
                continue
            if self.at_op("["):
                self.next()
                index = self.parse_expr()
                self.expect_op("]")
                expr = Index(span=expr.span, receiver=expr, index=index)
                continue
            break
        return expr

    def parse_args(self) -> list:
        self.expect_op("(")
        args: list = []
        while not self.at_op(")"):
            args.append(self.parse_expr())
            self.accept_op(",")
        self.expect_op(")")
        return args

    def parse_primary(self):
        t = self.peek()

        if t.kind == "INT":
            self.next()
            return IntLit(span=t.span, value=t.value)
        if t.kind == "STRING":
            self.next()
            return StrLit(span=t.span, value=t.value)
        if t.kind == "KEYWORD" and t.value in ("true", "false"):
            self.next()
            return BoolLit(span=t.span, value=(t.value == "true"))
        if t.kind == "KEYWORD" and t.value == "Some":
            self.next()
            self.expect_op("(")
            value = self.parse_expr()
            self.expect_op(")")
            return SomeExpr(span=t.span, value=value)
        if t.kind == "KEYWORD" and t.value == "None":
            self.next()
            return NoneExpr(span=t.span)
        if t.kind == "KEYWORD" and t.value == "Ok":
            self.next()
            self.expect_op("(")
            value = self.parse_expr()
            self.expect_op(")")
            return OkExpr(span=t.span, value=value)
        if t.kind == "KEYWORD" and t.value == "Err":
            self.next()
            self.expect_op("(")
            value = self.parse_expr()
            self.expect_op(")")
            return ErrExpr(span=t.span, value=value)
        if t.kind == "KEYWORD" and t.value == "match":
            start = self.next()
            subject = self.parse_expr()
            arms = self.parse_match_arms()
            return MatchExpr(span=start.span, subject=subject, arms=arms)
        if t.kind == "OP" and t.value == "[":
            self.next()
            elements: list = []
            while not self.at_op("]"):
                elements.append(self.parse_expr())
                self.accept_op(",")
            self.expect_op("]")
            return ListLit(span=t.span, elements=elements)
        if t.kind == "OP" and t.value == "{":
            # Map literal: { "k": v, ... } or {}.
            self.next()
            entries: list = []
            while not self.at_op("}"):
                key = self.parse_expr()
                self.expect_op(":")
                value = self.parse_expr()
                entries.append((key, value))
                self.accept_op(",")
            self.expect_op("}")
            return MapLit(span=t.span, entries=entries)
        if t.kind == "OP" and t.value == "(":
            self.next()
            expr = self.parse_expr()
            self.expect_op(")")
            return expr
        if t.kind == "IDENT":
            name_tok = self.next()
            name = name_tok.value
            # Qualified path: Shape::Circle(3) or std::sort::f(...)
            parts = [name]
            while self.at_op("::"):
                self.next()
                parts.append(self.expect_ident().value)
            qualified = "::".join(parts)
            if self.at_op("("):
                args = self.parse_args()
                if len(parts) == 2:
                    # Enum literal: Enum::Variant(args). Longer qualified
                    # paths (e.g. std::sort::sort_ints(...)) are calls.
                    return EnumLit(span=name_tok.span, enum_name="::".join(parts[:-1]),
                                   variant=parts[-1], args=args)
                return Call(span=name_tok.span, callee=qualified, args=args)
            if len(parts) == 2:
                # Bare qualified path, e.g. Shape::Circle with no args.
                return EnumLit(span=name_tok.span, enum_name="::".join(parts[:-1]),
                               variant=parts[-1], args=[])
            # Struct literal: Point { x: 1, y: 2 } — only when the next
            # tokens look like `{ field: ... }` (capitalized name).
            if name[:1].isupper() and self.at_op("{"):
                nxt = self.peek(1)
                nxt2 = self.peek(2)
                if (nxt.kind == "OP" and nxt.value == "}") or (
                        nxt.kind == "IDENT" and nxt2.kind == "OP" and nxt2.value == ":"):
                    self.next()  # {
                    fields: list[tuple[str, object]] = []
                    while not self.at_op("}"):
                        fname = self.expect_ident().value
                        self.expect_op(":")
                        fval = self.parse_expr()
                        fields.append((fname, fval))
                        self.accept_op(",")
                    self.expect_op("}")
                    return StructLit(span=name_tok.span, name=name, fields=fields)
            return Ident(span=name_tok.span, name=name)
        raise LatticeError("E1005", t.span.line, t.span.col,
                           f"expected an expression but found {t.value!r}", self.filename)


def parse_source(source: str, filename: str = "<unknown>") -> Program:
    """Tokenize + parse a Lattice source string into a Program."""
    return Parser(tokenize(source, filename), filename).parse_program()
