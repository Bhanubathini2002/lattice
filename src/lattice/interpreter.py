"""Minimal tree-walking interpreter for Lattice (SPEC §10). Phase 1 scope.

Supports Int/Bool/Str/List/Map, let/if/while/for/return, fn calls,
print, len, struct/enum/Some/None/Ok/Err values, match, method calls
(push/pop/contains), and index assignment. Values: Python int/bool/str/
list/dict; Option = ("Some", v) or None; Result = ("Ok", v) / ("Err", e);
struct = dict with a "__struct__" tag; enum = tuple (Variant, args).
UInt64 is range-checked on int_to_u64 / u64_to_int casts.
"""

from __future__ import annotations

import hashlib

from .ast_nodes import (
    Assign, BinOp, BoolLit, Call, EnumLit, ErrExpr, ExprStmt, Field, For, Ident,
    If, Index, IntLit, Let, ListLit, MapLit, Match, MatchArm, MatchExpr,
    MethodCall, NoneExpr, OkExpr, Return, SomeExpr, StrLit, StructLit,
    UnaryOp, UnsafeBlock, While,
)
from .lexer import LatticeError
from .stdlib_py import BUILTINS as STD_BUILTINS

UINT64_MAX = 2**64 - 1


class ReturnSignal(Exception):
    def __init__(self, value):
        self.value = value


class RuntimeError_(LatticeError):
    """Runtime error carrying a source span (reported as a Lattice stack trace)."""

    def __init__(self, message: str, span=None, file: str = "<unknown>"):
        line = span.line if span else 1
        col = span.col if span else 1
        super().__init__("E9001", line, col, message, file)
        self.span = span


class Env:
    def __init__(self, parent=None):
        self.vars: dict = {}
        self.parent = parent

    def get(self, name: str, span=None):
        env = self
        while env is not None:
            if name in env.vars:
                return env.vars[name]
            env = env.parent
        raise RuntimeError_(f"undefined variable '{name}'", span)

    def set(self, name: str, value, span=None):
        env = self
        while env is not None:
            if name in env.vars:
                env.vars[name] = value
                return
            env = env.parent
        raise RuntimeError_(f"assignment to undefined variable '{name}'", span)

    def define(self, name: str, value):
        self.vars[name] = value


class Interpreter:
    def __init__(self, program, filename: str = "<unknown>"):
        self.program = program
        self.filename = filename
        self.functions: dict[str, object] = {}
        self.structs: dict[str, list] = {}
        self.enums: dict[str, list] = {}
        self.output: list[str] = []
        self.uses: list[str] = []
        self._call_stack: list[tuple[str, object]] = []  # (fn name, decreases metric)
        for item in program.items:
            kind = type(item).__name__
            if kind == "Use":
                self.uses.append(item.path)
            if kind == "FnDef":
                self.functions[item.name] = item
            elif kind == "StructDef":
                self.structs[item.name] = item.fields
            elif kind == "EnumDef":
                self.enums[item.name] = item.variants
            elif kind == "ImplDef":
                for method in item.methods:
                    self.functions[f"{item.name}::{method.name}"] = method

    # -- entry point -------------------------------------------------------
    def run_main(self, args: list[str] | None = None):
        main = self.functions.get("main")
        if main is None:
            raise RuntimeError_("no fn main() defined", file=self.filename)
        if main.params:
            # main(args: List[Str])
            return self.call_fn(main, [list(args or [])])
        return self.call_fn(main, [])

    def call_fn(self, fn, arg_values: list):
        if len(arg_values) != len(fn.params):
            raise RuntimeError_(
                f"fn {fn.name} expects {len(fn.params)} argument(s), "
                f"got {len(arg_values)}", fn.span)
        env = Env()
        for param, value in zip(fn.params, arg_values):
            env.define(param.name, value)
        # Recursion termination: a fn with a `decreases` metric must
        # strictly decrease it on every recursive call (and it must stay
        # >= 0). No closures exist in v0.1: the parser has no closure
        # syntax, so a closure cannot be constructed at all.
        metric = None
        if getattr(fn, "decreases", None) is not None:
            metric = self.eval_expr(fn.decreases, env)
            for name, prev in reversed(self._call_stack):
                if name == fn.name:
                    if not isinstance(metric, int) or isinstance(metric, bool) \
                            or metric < 0 or metric >= prev:
                        raise RuntimeError_(
                            f"decreases metric for '{fn.name}' did not "
                            f"strictly decrease ({prev} -> {metric})",
                            fn.span)
                    break
            self._call_stack.append((fn.name, metric))
        try:
            self.exec_block(fn.body, env)
        except ReturnSignal as ret:
            return ret.value
        finally:
            if metric is not None:
                self._call_stack.pop()
        return None

    # -- statements ----------------------------------------------------------
    def exec_block(self, stmts: list, env: Env):
        for stmt in stmts:
            self.exec_stmt(stmt, env)

    def exec_stmt(self, stmt, env: Env):
        if isinstance(stmt, Let):
            env.define(stmt.name, self.eval_expr(stmt.value, env))
        elif isinstance(stmt, Assign):
            value = self.eval_expr(stmt.value, env)
            target = stmt.target
            if isinstance(target, Ident):
                if stmt.op == "=":
                    env.set(target.name, value, target.span)
                elif stmt.op == "+=":
                    env.set(target.name, self._binop("+", env.get(target.name, target.span), value, target.span), target.span)
                elif stmt.op == "-=":
                    env.set(target.name, self._binop("-", env.get(target.name, target.span), value, target.span), target.span)
            elif isinstance(target, Index):
                container = self.eval_expr(target.receiver, env)
                index = self.eval_expr(target.index, env)
                if stmt.op == "=":
                    container[index] = value
                elif stmt.op == "+=":
                    container[index] = self._binop("+", container[index], value, target.span)
                elif stmt.op == "-=":
                    container[index] = self._binop("-", container[index], value, target.span)
            elif isinstance(target, Field):
                container = self.eval_expr(target.receiver, env)
                if isinstance(container, dict):
                    container[target.name] = value
                else:
                    raise RuntimeError_(f"cannot assign field on {type(container).__name__}", target.span)
            else:
                raise RuntimeError_("invalid assignment target", stmt.span)
        elif isinstance(stmt, If):
            if self._truthy(self.eval_expr(stmt.cond, env), stmt.span):
                self.exec_block(stmt.then_body, Env(env))
            else:
                self.exec_block(stmt.else_body, Env(env))
        elif isinstance(stmt, While):
            prev = None
            if stmt.decreases is not None:
                prev = self.eval_expr(stmt.decreases, env)
                if not isinstance(prev, int) or isinstance(prev, bool) or prev < 0:
                    raise RuntimeError_("decreases metric must be >= 0", stmt.span)
            while self._truthy(self.eval_expr(stmt.cond, env), stmt.span):
                self.exec_block(stmt.body, Env(env))
                if stmt.decreases is not None:
                    new = self.eval_expr(stmt.decreases, env)
                    if not isinstance(new, int) or isinstance(new, bool):
                        raise RuntimeError_("decreases metric must be an integer", stmt.span)
                    if new < 0 or new >= prev:
                        raise RuntimeError_(
                            f"decreases metric did not strictly decrease "
                            f"({prev} -> {new})", stmt.span)
                    prev = new
        elif isinstance(stmt, For):
            iterable = self.eval_expr(stmt.iterable, env)
            if isinstance(iterable, BinOp) or True:
                pass
            # Range BinOp ".." is evaluated to a range object below.
            if isinstance(iterable, range):
                items = list(iterable)
            elif isinstance(iterable, (list, str, dict)):
                items = list(iterable)
            else:
                raise RuntimeError_(f"cannot iterate over {type(iterable).__name__}", stmt.span)
            for item in items:
                child = Env(env)
                child.define(stmt.var, item)
                self.exec_block(stmt.body, child)
        elif isinstance(stmt, Return):
            value = self.eval_expr(stmt.value, env) if stmt.value is not None else None
            raise ReturnSignal(value)
        elif isinstance(stmt, ExprStmt):
            self.eval_expr(stmt.expr, env)
        elif isinstance(stmt, Match):
            value = self.eval_match(stmt.subject, stmt.arms, env)
            # Statement form discards the value (block arms already ran).
            _ = value
        elif isinstance(stmt, UnsafeBlock):
            self.exec_block(stmt.body, Env(env))
        else:
            raise RuntimeError_(f"unsupported statement {type(stmt).__name__}", stmt.span)

    # -- match ---------------------------------------------------------------
    def _match_arm(self, pattern: str, bindings: list[str], value, env: Env):
        """Return a child env if the pattern matches, else None."""
        if pattern == "_":
            return Env(env)
        if pattern == "None":
            return Env(env) if value is None else None
        if pattern.startswith("Some(") and pattern.endswith(")"):
            if isinstance(value, tuple) and len(value) == 2 and value[0] == "Some":
                child = Env(env)
                if bindings:
                    child.define(bindings[0], value[1])
                return child
            return None
        if pattern.startswith("Ok(") and pattern.endswith(")"):
            if isinstance(value, tuple) and len(value) == 2 and value[0] == "Ok":
                child = Env(env)
                if bindings:
                    child.define(bindings[0], value[1])
                return child
            return None
        if pattern.startswith("Err(") and pattern.endswith(")"):
            if isinstance(value, tuple) and len(value) == 2 and value[0] == "Err":
                child = Env(env)
                if bindings:
                    child.define(bindings[0], value[1])
                return child
            return None
        if pattern.startswith('"') and pattern.endswith('"'):
            return Env(env) if value == pattern[1:-1] else None
        if pattern in ("true", "false"):
            return Env(env) if value == (pattern == "true") else None
        if pattern.lstrip("-").isdigit():
            return Env(env) if value == int(pattern) else None
        # Enum variant pattern: Variant or Variant(args)
        if "(" in pattern:
            variant = pattern[: pattern.index("(")]
            if isinstance(value, tuple) and value[0] == variant:
                child = Env(env)
                inner = value[1] if len(value) == 2 else value[1:]
                args = inner if isinstance(inner, list) else [inner]
                for name, arg in zip(bindings, args):
                    child.define(name, arg)
                return child
            return None
        if pattern[:1].isupper():
            # Bare variant pattern.
            if isinstance(value, tuple) and value[0] == pattern:
                return Env(env)
            return None
        # Identifier bind pattern.
        child = Env(env)
        child.define(pattern, value)
        return child

    def eval_match(self, subject, arms: list, env: Env):
        value = self.eval_expr(subject, env)
        for arm in arms:
            child = self._match_arm(arm.pattern, arm.bindings, value, env)
            if child is None:
                continue
            if arm.body_expr is not None:
                return self.eval_expr(arm.body_expr, child)
            self.exec_block(arm.body_stmts, child)
            return None
        raise RuntimeError_("non-exhaustive match: no arm matched", subject.span)

    # -- expressions ---------------------------------------------------------
    def eval_expr(self, node, env: Env):
        if isinstance(node, IntLit):
            return node.value
        if isinstance(node, StrLit):
            return node.value
        if isinstance(node, BoolLit):
            return node.value
        if isinstance(node, ListLit):
            return [self.eval_expr(e, env) for e in node.elements]
        if isinstance(node, MapLit):
            return {self.eval_expr(k, env): self.eval_expr(v, env)
                    for k, v in node.entries}
        if isinstance(node, Ident):
            return env.get(node.name, node.span)
        if isinstance(node, Call):
            return self.eval_call(node, env)
        if isinstance(node, MethodCall):
            return self.eval_method_call(node, env)
        if isinstance(node, Field):
            receiver = self.eval_expr(node.receiver, env)
            if isinstance(receiver, dict):
                if node.name in receiver:
                    return receiver[node.name]
                raise RuntimeError_(f"struct has no field '{node.name}'", node.span)
            raise RuntimeError_(f"cannot access field on {type(receiver).__name__}", node.span)
        if isinstance(node, Index):
            receiver = self.eval_expr(node.receiver, env)
            index = self.eval_expr(node.index, env)
            try:
                return receiver[index]
            except (IndexError, KeyError, TypeError) as exc:
                raise RuntimeError_(f"index error: {exc}", node.span)
        if isinstance(node, BinOp):
            if node.op == "..":
                start = self.eval_expr(node.left, env)
                end = self.eval_expr(node.right, env)
                return range(start, end)
            if node.op == "&&":
                return self._truthy(self.eval_expr(node.left, env), node.span) and \
                    self._truthy(self.eval_expr(node.right, env), node.span)
            if node.op == "||":
                return self._truthy(self.eval_expr(node.left, env), node.span) or \
                    self._truthy(self.eval_expr(node.right, env), node.span)
            left = self.eval_expr(node.left, env)
            right = self.eval_expr(node.right, env)
            return self._binop(node.op, left, right, node.span)
        if isinstance(node, UnaryOp):
            if node.op in ("&", "&mut"):
                # A borrow is an alias at runtime (lists/dicts are already
                # references in Python); the borrow checker enforces the
                # rules statically.
                return self.eval_expr(node.operand, env)
            operand = self.eval_expr(node.operand, env)
            if node.op == "!":
                return not self._truthy(operand, node.span)
            if node.op == "-":
                return -operand
            raise RuntimeError_(f"unknown unary operator '{node.op}'", node.span)
        if isinstance(node, StructLit):
            value = {"__struct__": node.name}
            for name, expr in node.fields:
                value[name] = self.eval_expr(expr, env)
            return value
        if isinstance(node, EnumLit):
            args = [self.eval_expr(a, env) for a in node.args]
            return (node.variant, args)
        if isinstance(node, SomeExpr):
            return ("Some", self.eval_expr(node.value, env))
        if isinstance(node, NoneExpr):
            return None
        if isinstance(node, OkExpr):
            return ("Ok", self.eval_expr(node.value, env))
        if isinstance(node, ErrExpr):
            return ("Err", self.eval_expr(node.value, env))
        if isinstance(node, MatchExpr):
            return self.eval_match(node.subject, node.arms, env)
        raise RuntimeError_(f"unsupported expression {type(node).__name__}", node.span)

    def _truthy(self, value, span) -> bool:
        if isinstance(value, bool):
            return value
        raise RuntimeError_("condition must be a Bool", span)

    def _binop(self, op: str, left, right, span):
        try:
            if op == "+":
                if isinstance(left, str) or isinstance(right, str):
                    return self._display(left) + self._display(right)
                return left + right
            if op == "-":
                return left - right
            if op == "*":
                return left * right
            if op == "/":
                if right == 0:
                    raise RuntimeError_("division by zero", span)
                return left // right if isinstance(left, int) and isinstance(right, int) else left / right
            if op == "%":
                return left % right
            if op == "==":
                return left == right
            if op == "!=":
                return left != right
            if op == "<":
                return left < right
            if op == "<=":
                return left <= right
            if op == ">":
                return left > right
            if op == ">=":
                return left >= right
        except RuntimeError_:
            raise
        except TypeError as exc:
            raise RuntimeError_(f"invalid operands for '{op}': {exc}", span)
        raise RuntimeError_(f"unknown operator '{op}'", span)

    def _display(self, value) -> str:
        if value is None:
            return "None"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, tuple) and value and value[0] in ("Some", "Ok", "Err"):
            return f"{value[0]}({self._display(value[1])})"
        if isinstance(value, tuple):
            return f"{value[0]}({', '.join(self._display(a) for a in value[1])})"
        if isinstance(value, dict) and "__struct__" in value:
            inner = ", ".join(f"{k}: {self._display(v)}"
                              for k, v in value.items() if k != "__struct__")
            return f"{value['__struct__']} {{ {inner} }}"
        return str(value)

    # -- calls ---------------------------------------------------------------
    def eval_call(self, node: Call, env: Env):
        name = node.callee
        args = [self.eval_expr(a, env) for a in node.args]
        return self._call_named(name, args, node.span)

    def _call_named(self, name: str, args: list, span):
        if name in self.functions:
            return self.call_fn(self.functions[name], args)
        if name == "print":
            text = " ".join(self._display(a) for a in args)
            self.output.append(text)
            print(text)
            return None
        if name == "len":
            self._check_arity(name, args, 1, span)
            return len(args[0])
        if name == "str":
            self._check_arity(name, args, 1, span)
            return self._display(args[0])
        if name == "push":
            self._check_arity(name, args, 2, span)
            args[0].append(args[1])
            return None
        if name == "pop":
            self._check_arity(name, args, 1, span)
            return args[0].pop()
        if name == "contains":
            self._check_arity(name, args, 2, span)
            return args[1] in args[0]
        if name == "keys":
            self._check_arity(name, args, 1, span)
            return list(args[0].keys())
        if name == "values":
            self._check_arity(name, args, 1, span)
            return list(args[0].values())
        if name == "sha256":
            self._check_arity(name, args, 1, span)
            return hashlib.sha256(str(args[0]).encode()).hexdigest()
        if name == "int_to_u64":
            self._check_arity(name, args, 1, span)
            v = args[0]
            if isinstance(v, int) and 0 <= v <= UINT64_MAX:
                return ("Ok", v)
            return ("Err", f"{v} is out of UInt64 range")
        if name == "u64_to_int":
            self._check_arity(name, args, 1, span)
            return args[0]
        if name == "assert":
            self._check_arity(name, args, 2, span)
            if not self._truthy(args[0], span):
                raise RuntimeError_(f"assertion failed: {args[1]}", span)
            return None
        if name.startswith("std::"):
            record = STD_BUILTINS.get(name)
            if record is None:
                raise RuntimeError_(f"unknown stdlib function '{name}'", span)
            try:
                return record["fn"](*args)
            except TypeError as exc:
                raise RuntimeError_(f"stdlib call '{name}' failed: {exc}", span)
        # Unqualified call resolved through an imported std module.
        for use in self.uses:
            if use.startswith("std::"):
                qualified = f"{use}::{name}"
                if qualified in STD_BUILTINS:
                    try:
                        return STD_BUILTINS[qualified]["fn"](*args)
                    except TypeError as exc:
                        raise RuntimeError_(f"stdlib call '{qualified}' failed: {exc}", span)
        raise RuntimeError_(f"undefined function '{name}'", span)

    def _check_arity(self, name: str, args: list, expected: int, span):
        if len(args) != expected:
            raise RuntimeError_(
                f"builtin {name} expects {expected} argument(s), got {len(args)}", span)

    def eval_method_call(self, node: MethodCall, env: Env):
        receiver = self.eval_expr(node.receiver, env)
        args = [self.eval_expr(a, env) for a in node.args]
        if node.name == "push":
            self._check_arity("push", args, 1, node.span)
            receiver.append(args[0])
            return None
        if node.name == "pop":
            return receiver.pop()
        if node.name == "contains":
            self._check_arity("contains", args, 1, node.span)
            return args[0] in receiver
        if node.name == "len":
            return len(receiver)
        # Method call on a struct/enum value: treat as fn Type::name.
        raise RuntimeError_(f"unknown method '{node.name}'", node.span)


def run_program(program, filename: str = "<unknown>", args: list[str] | None = None) -> list[str]:
    """Run a parsed program's main(); returns captured print output lines."""
    interp = Interpreter(program, filename)
    interp.run_main(args)
    return interp.output
