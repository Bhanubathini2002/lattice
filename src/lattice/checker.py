"""Real bidirectional type checker for Lattice (SPEC §8).

Original work by SLRB Labs.

Checks, with file:line:col diagnostics:
- ``let`` type inference when the annotation is omitted (bidirectional:
  the expected type flows into literals, ``Some``/``Ok``/``Err``,
  list/map literals, so e.g. ``let x: Option[Int] = None`` types as
  ``Option[Int]`` instead of ``Option[Unknown]``).
- fn signatures incl. ``effects {...}`` (recorded for the effect
  checker) and ``contract Name`` (the contract must exist; its
  requires/ensures are checked against the fn's parameters + ``result``).
- struct/enum declarations, ``use`` imports (``std::*`` names are
  resolved against the registry in :mod:`lattice.stdlib_py`).
- calls: arity (E1003) + argument types (E1001).
- indexing (List/Map/Slice/Str) and field access on structs (E1005).
- method calls ``xs.push(v)`` / ``xs.len()`` etc.
- match exhaustiveness: warning W1001 when no arm can cover every
  value and no ``_``/bind arm is present; error E1001 when an arm (or
  every arm) can never match the subject's type.
- Option/Result construction, ``&T``/``&mut T`` types (a ``&mut`` value
  passed where ``&`` is expected is E1001), UInt64 range literals
  (a literal > 2**64-1 in a UInt64 position is E1001), no implicit
  Int -> UInt64 conversion (use ``int_to_u64``).
- unknown names (E1002), duplicate definitions (E1004), return-type
  mismatches (E1006).

Error codes: E1001 type mismatch, E1002 unknown name, E1003 arity,
E1004 duplicate definition, E1005 bad index/field, E1006 return
mismatch. Warnings: W1001 non-exhaustive match, W1002 ``while`` without
``decreases``, W1003 recursive call without a ``decreases`` annotation.

Types are canonical strings exactly as the parser produces them, e.g.
``"Int"``, ``"List[Int]"``, ``"Option[Int]"``, ``"&mut List[Int]"``.
``"Unknown"`` is the wildcard used when an earlier error already
suppressed a type; it unifies with everything so one mistake does not
cascade into dozens of diagnostics. ``"Any"`` is the same idea for
builtin signatures.
"""

from __future__ import annotations

from .ast_nodes import (
    Assign, BinOp, BoolLit, Call, Contract, EnumDef, EnumLit, ErrExpr,
    ExprStmt, Field, For, Ident, If, Index, IntLit, Let, ListLit, MapLit,
    Match, MatchArm, MatchExpr, MethodCall, NoneExpr, OkExpr, Return,
    SomeExpr, StrLit, StructDef, StructLit, UnaryOp, UnsafeBlock, Use,
    While,
)
from .diagnostics import Diagnostic
from .stdlib_py import BUILTINS as STD_BUILTINS, STD_MODULES

UINT64_MAX = 2**64 - 1
COPY_TYPES = {"Int", "Bool", "UInt64", "Str"}


# ---------------------------------------------------------------------------
# type-string helpers
# ---------------------------------------------------------------------------

def split_generic(type_str: str):
    """'List[Int]' -> ('List', ['Int']); 'Int' -> ('Int', [])."""
    if "[" not in type_str or not type_str.endswith("]"):
        return type_str, []
    base = type_str[: type_str.index("[")]
    inner = type_str[type_str.index("[") + 1: -1]
    args: list[str] = []
    depth = 0
    cur = ""
    for ch in inner:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        args.append(cur.strip())
    return base, args


def base_of(type_str: str) -> str:
    if type_str.startswith("&mut "):
        return base_of(type_str[5:])
    if type_str.startswith("&"):
        return base_of(type_str[1:])
    base, _ = split_generic(type_str)
    return base


def is_ref(type_str: str) -> bool:
    return type_str.startswith("&")


def is_mut_ref(type_str: str) -> bool:
    return type_str.startswith("&mut ")


def ref_inner(type_str: str) -> str:
    if type_str.startswith("&mut "):
        return type_str[5:]
    if type_str.startswith("&"):
        return type_str[1:]
    return type_str


def is_copy(type_str: str) -> bool:
    """Int/Bool/UInt64/Str are Copy; refs are Copy; everything else moves."""
    if type_str in ("Unknown", "Any"):
        return True
    if is_ref(type_str):
        return True
    return base_of(type_str) in COPY_TYPES


def substitute(type_str: str, mapping: dict) -> str:
    if type_str in mapping:
        return mapping[type_str]
    base, args = split_generic(type_str)
    if not args:
        return type_str
    return f"{base}[{', '.join(substitute(a, mapping) for a in args)}]"


def unify(expected: str, actual: str) -> bool:
    """True if a value of type ``actual`` may be used where ``expected`` is wanted."""
    if expected in ("Unknown", "Any") or actual in ("Unknown", "Any"):
        return True
    if expected == actual:
        return True
    # A reference is only compatible with the same reference kind; a
    # &mut value is NOT a & value (and vice versa) — checked explicitly
    # by callers so the message can name the mismatch.
    if is_ref(expected) or is_ref(actual):
        if is_ref(expected) != is_ref(actual):
            return False
        if is_mut_ref(expected) != is_mut_ref(actual):
            return False
        return unify(ref_inner(expected), ref_inner(actual))
    e_base, e_args = split_generic(expected)
    a_base, a_args = split_generic(actual)
    if e_base != a_base or len(e_args) != len(a_args):
        return False
    return all(unify(e, a) for e, a in zip(e_args, a_args))


def bind_type_vars(pattern: str, actual: str, mapping: dict) -> bool:
    """Bind single-letter type variables (T/K/V/E) in ``pattern`` from ``actual``."""
    if pattern in ("T", "K", "V", "E"):
        if pattern in mapping:
            return unify(mapping[pattern], actual)
        mapping[pattern] = actual
        return True
    if pattern in ("Unknown", "Any"):
        return True
    if is_ref(pattern) or is_ref(actual):
        if is_ref(pattern) != is_ref(actual):
            return False
        if is_mut_ref(pattern) != is_mut_ref(actual):
            return False
        return bind_type_vars(ref_inner(pattern), ref_inner(actual), mapping)
    p_base, p_args = split_generic(pattern)
    a_base, a_args = split_generic(actual)
    if p_base != a_base or len(p_args) != len(a_args):
        return False
    return all(bind_type_vars(p, a, mapping)
               for p, a in zip(p_args, a_args))


# ---------------------------------------------------------------------------
# builtin signatures: name -> (param types, return type, effects)
# ---------------------------------------------------------------------------

BUILTIN_SIGS: dict[str, tuple[list[str], str, set[str]]] = {
    "len": (["Any"], "Int", set()),
    "print": (["Any"], "()", {"io"}),
    "str": (["Any"], "Str", set()),
    "push": (["List[T]", "T"], "()", {"alloc"}),
    "pop": (["List[T]"], "T", {"alloc"}),
    "contains": (["List[T]", "T"], "Bool", set()),
    "keys": (["Map[K, V]"], "List[K]", set()),
    "values": (["Map[K, V]"], "List[V]", set()),
    "sha256": (["Str"], "Str", set()),
    "int_to_u64": (["Int"], "Result[UInt64, Str]", set()),
    "u64_to_int": (["UInt64"], "Int", set()),
    "assert": (["Bool", "Str"], "()", set()),
}


class FnSig:
    def __init__(self, name, params, ret, effects, contract_name, node):
        self.name = name
        self.params = params  # list[(name, type)]
        self.ret = ret or "()"
        self.effects = set(effects or [])
        self.contract_name = contract_name
        self.node = node


class TypeChecker:
    def __init__(self, program, filename: str = "<unknown>"):
        self.program = program
        self.filename = filename
        self.diagnostics: list[Diagnostic] = []
        self.structs: dict[str, list] = {}   # name -> [(field, type)]
        self.enums: dict[str, list] = {}     # name -> [(variant, [types])]
        self.contracts: dict[str, Contract] = {}
        self.functions: dict[str, FnSig] = {}
        self.uses: list[str] = []            # e.g. ["std::sort"]
        self._current_fn: FnSig | None = None
        self._permissive_names = False  # contract clauses checked standalone
        self._scopes: list[dict[str, str]] = []
        self._mutables: list[dict[str, bool]] = []

    # -- diagnostics -----------------------------------------------------
    def err(self, node, code: str, message: str):
        span = getattr(node, "span", None)
        self.diagnostics.append(Diagnostic(
            file=self.filename,
            line=span.line if span else 1,
            col=span.col if span else 1,
            code=code, severity="error", message=message))

    def warn(self, node, code: str, message: str):
        span = getattr(node, "span", None)
        self.diagnostics.append(Diagnostic(
            file=self.filename,
            line=span.line if span else 1,
            col=span.col if span else 1,
            code=code, severity="warning", message=message))

    # -- environment -----------------------------------------------------
    def lookup(self, name: str):
        for scope in reversed(self._scopes):
            if name in scope:
                return scope[name]
        return None

    def is_mutable(self, name: str) -> bool:
        for scope in reversed(self._mutables):
            if name in scope:
                return scope[name]
        return False

    def define(self, name: str, type_str: str, mutable: bool, node):
        if name in self._scopes[-1]:
            self.err(node, "E1004", f"duplicate definition of '{name}' in this scope")
            return
        self._scopes[-1][name] = type_str
        self._mutables[-1][name] = mutable

    # -- top level --------------------------------------------------------
    def check(self) -> list[Diagnostic]:
        self._collect_decls()
        for item in self.program.items:
            kind = type(item).__name__
            if kind == "Use":
                self._check_use(item)
            elif kind == "Contract":
                self._check_contract(item)
            elif kind == "FnDef":
                self._check_fn(item, self.functions.get(item.name))
            elif kind == "ImplDef":
                self._check_impl(item)
        return self.diagnostics

    def _collect_decls(self):
        seen: dict[str, object] = {}
        for item in self.program.items:
            kind = type(item).__name__
            if kind == "Use":
                self.uses.append(item.path)
            elif kind == "Contract":
                if item.name in seen:
                    self.err(item, "E1004", f"duplicate definition of '{item.name}'")
                seen[item.name] = item
                self.contracts[item.name] = item
            elif kind == "StructDef":
                if item.name in seen:
                    self.err(item, "E1004", f"duplicate definition of '{item.name}'")
                seen[item.name] = item
                self.structs[item.name] = item.fields
                names = [f for f, _ in item.fields]
                if len(set(names)) != len(names):
                    self.err(item, "E1004", f"struct '{item.name}' has duplicate fields")
                for _, ftype in item.fields:
                    self._check_type_known(ftype, item)
            elif kind == "EnumDef":
                if item.name in seen:
                    self.err(item, "E1004", f"duplicate definition of '{item.name}'")
                seen[item.name] = item
                self.enums[item.name] = item.variants
                names = [v for v, _ in item.variants]
                if len(set(names)) != len(names):
                    self.err(item, "E1004", f"enum '{item.name}' has duplicate variants")
                for _, vtypes in item.variants:
                    for vtype in vtypes:
                        self._check_type_known(vtype, item)
            elif kind == "FnDef":
                if item.name in seen:
                    self.err(item, "E1004", f"duplicate definition of function '{item.name}'")
                seen[item.name] = item
                self.functions[item.name] = FnSig(
                    item.name, [(p.name, p.type) for p in item.params],
                    item.ret_type, item.effects, item.contract_name, item)
                self._check_fn_signature(item)
            elif kind == "ImplDef":
                if item.contract_name and item.contract_name not in self.contracts:
                    # Contracts may be declared after the impl; defer: check later.
                    pass
                for method in item.methods:
                    qname = f"{item.name}::{method.name}"
                    if qname in self.functions:
                        self.err(method, "E1004", f"duplicate definition of '{qname}'")
                    self.functions[qname] = FnSig(
                        qname, [(p.name, p.type) for p in method.params],
                        method.ret_type, method.effects, method.contract_name, method)
                    self._check_fn_signature(method)
        # Deferred: impl contract names must exist.
        for item in self.program.items:
            if type(item).__name__ == "ImplDef" and item.contract_name \
                    and item.contract_name not in self.contracts:
                self.err(item, "E1002", f"unknown contract '{item.contract_name}'")

    def _check_fn_signature(self, fn):
        names = [p.name for p in fn.params]
        if len(set(names)) != len(names):
            self.err(fn, "E1004", f"function '{fn.name}' has duplicate parameters")
        for p in fn.params:
            self._check_type_known(p.type, p)
        if fn.ret_type:
            self._check_type_known(fn.ret_type, fn)
        if fn.contract_name and fn.contract_name not in self.contracts:
            # Contracts may appear after the fn; check after collection.
            pass

    def _check_type_known(self, type_str: str, node):
        if type_str in ("Unknown", "Any"):
            return
        inner = type_str
        if is_ref(inner):
            inner = ref_inner(inner)
        base, args = split_generic(inner)
        if base in ("Int", "UInt64", "Bool", "Str", "List", "Map", "Slice",
                    "Option", "Result", "T", "K", "V", "E"):
            for arg in args:
                self._check_type_known(arg, node)
            return
        if base in self.structs or base in self.enums:
            for arg in args:
                self._check_type_known(arg, node)
            return
        # A qualified std type or a not-yet-collected name: structs/enums
        # are all collected before this runs, so this is genuinely unknown.
        if "::" in base:
            return
        self.err(node, "E1002", f"unknown type '{base}'")

    def _check_use(self, item: Use):
        if item.path == "std" or item.path.startswith("std::"):
            parts = item.path.split("::")
            if len(parts) == 2 and parts[1] not in STD_MODULES:
                self.err(item, "E1002", f"unknown stdlib module 'std::{parts[1]}'")
            elif len(parts) > 2:
                qualified = item.path
                if qualified not in STD_BUILTINS:
                    self.err(item, "E1002", f"unknown stdlib item '{qualified}'")
        # Non-std uses are provider paths; the resolver is out of scope
        # for v0.1 and they are not an error here.

    def _check_contract(self, contract: Contract):
        # Standalone contract clauses name the parameters of whichever fn
        # uses the contract, so check them only with a permissive env
        # (unknown names are not errors here; they are checked per-fn).
        self._scopes.append({})
        self._mutables.append({})
        self._permissive_names = True
        for expr in (contract.requires, contract.ensures, contract.terminates):
            if expr is not None:
                self._expr_type(expr)
        self._permissive_names = False
        self._scopes.pop()
        self._mutables.pop()

    def _check_impl(self, impl):
        for method in impl.methods:
            self._check_fn(method, self.functions.get(f"{impl.name}::{method.name}"))

    # -- functions --------------------------------------------------------
    def _check_fn(self, fn, sig: FnSig | None):
        if sig is None:
            sig = FnSig(fn.name, [(p.name, p.type) for p in fn.params],
                        fn.ret_type, fn.effects, fn.contract_name, fn)
        if fn.contract_name and fn.contract_name not in self.contracts:
            self.err(fn, "E1002", f"unknown contract '{fn.contract_name}'")
        prev = self._current_fn
        self._current_fn = sig
        self._scopes.append({})
        self._mutables.append({})
        for name, type_str in sig.params:
            self._scopes[-1][name] = type_str
            self._mutables[-1][name] = False
        # Contract clauses checked against this fn's parameters + result.
        if fn.contract_name and fn.contract_name in self.contracts:
            contract = self.contracts[fn.contract_name]
            self._scopes[-1]["result"] = sig.ret
            for expr in (contract.requires, contract.ensures, contract.terminates):
                if expr is not None:
                    t = self._expr_type(expr)
                    if t not in ("Bool", "Unknown", "Any") and expr is not contract.terminates:
                        self.err(expr, "E1001",
                                 f"contract clause must be Bool, got {t}")
            del self._scopes[-1]["result"]
        self._check_block(fn.body)
        if sig.ret not in ("()", "Unknown", "Any") and not self._has_return(fn.body):
            self.err(fn, "E1006",
                     f"function '{fn.name}' may finish without returning {sig.ret}")
        self._scopes.pop()
        self._mutables.pop()
        self._current_fn = prev

    def _has_return(self, stmts) -> bool:
        for stmt in stmts or []:
            if isinstance(stmt, Return):
                return True
            for attr in ("then_body", "else_body", "body"):
                body = getattr(stmt, attr, None)
                if isinstance(body, list) and self._has_return(body):
                    return True
            if isinstance(stmt, Match):
                for arm in stmt.arms:
                    if self._has_return(arm.body_stmts):
                        return True
        return False

    def _check_block(self, stmts):
        for stmt in stmts or []:
            self._check_stmt(stmt)

    # -- statements ---------------------------------------------------------
    def _check_stmt(self, stmt):
        if isinstance(stmt, Let):
            value_type = self._expr_type(stmt.value, expected=stmt.type)
            if stmt.type:
                self._check_type_known(stmt.type, stmt)
                if not unify(stmt.type, value_type):
                    self.err(stmt.value, "E1001",
                             f"let '{stmt.name}' declared {stmt.type} "
                             f"but value has type {value_type}")
                declared = stmt.type
            else:
                declared = value_type
            self.define(stmt.name, declared, stmt.mutable, stmt)
        elif isinstance(stmt, Assign):
            target_type = self._expr_type(stmt.target)
            value_type = self._expr_type(stmt.value, expected=target_type)
            if isinstance(stmt.target, Ident):
                if not self.is_mutable(stmt.target.name) \
                        and self.lookup(stmt.target.name) is not None:
                    self.err(stmt, "E1001",
                             f"cannot assign to immutable variable '{stmt.target.name}'")
            if stmt.op in ("+=", "-="):
                if target_type not in ("Int", "UInt64", "Unknown", "Any"):
                    self.err(stmt, "E1001",
                             f"'{stmt.op}' requires a numeric target, got {target_type}")
            elif not unify(target_type, value_type):
                self.err(stmt.value, "E1001",
                         f"assignment type mismatch: target is {target_type}, "
                         f"value is {value_type}")
        elif isinstance(stmt, If):
            cond = self._expr_type(stmt.cond)
            if cond not in ("Bool", "Unknown", "Any"):
                self.err(stmt.cond, "E1001", f"if condition must be Bool, got {cond}")
            self._scopes.append({}); self._mutables.append({})
            self._check_block(stmt.then_body)
            self._scopes.pop(); self._mutables.pop()
            if stmt.else_body:
                self._scopes.append({}); self._mutables.append({})
                self._check_block(stmt.else_body)
                self._scopes.pop(); self._mutables.pop()
        elif isinstance(stmt, While):
            cond = self._expr_type(stmt.cond)
            if cond not in ("Bool", "Unknown", "Any"):
                self.err(stmt.cond, "E1001", f"while condition must be Bool, got {cond}")
            if stmt.decreases is not None:
                dt = self._expr_type(stmt.decreases)
                if dt not in ("Int", "UInt64", "Unknown", "Any"):
                    self.err(stmt.decreases, "E1001",
                             f"decreases metric must be Int or UInt64, got {dt}")
            else:
                self.warn(stmt, "W1002",
                          "while loop without a decreases metric may not terminate")
            self._scopes.append({}); self._mutables.append({})
            self._check_block(stmt.body)
            self._scopes.pop(); self._mutables.pop()
        elif isinstance(stmt, For):
            iter_type = self._expr_type(stmt.iterable)
            var_type = self._for_var_type(stmt.iterable, iter_type, stmt)
            self._scopes.append({var_type and stmt.var: var_type} if var_type else {stmt.var: "Unknown"})
            self._mutables.append({stmt.var: False})
            self._check_block(stmt.body)
            self._scopes.pop(); self._mutables.pop()
        elif isinstance(stmt, Return):
            if self._current_fn is None:
                return
            want = self._current_fn.ret
            if stmt.value is None:
                if want not in ("()", "Unknown", "Any"):
                    self.err(stmt, "E1006",
                             f"return without a value in function returning {want}")
            else:
                got = self._expr_type(stmt.value, expected=want)
                if not unify(want, got):
                    self.err(stmt.value, "E1006",
                             f"return type mismatch: function returns {want}, "
                             f"got {got}")
        elif isinstance(stmt, ExprStmt):
            self._expr_type(stmt.expr)
        elif isinstance(stmt, Match):
            self._check_match(stmt.subject, stmt.arms, is_expr=False)
        elif isinstance(stmt, UnsafeBlock):
            self._scopes.append({}); self._mutables.append({})
            self._check_block(stmt.body)
            self._scopes.pop(); self._mutables.pop()

    def _for_var_type(self, iterable, iter_type, stmt):
        if isinstance(iterable, BinOp) and iterable.op == "..":
            return "Int"
        # Reads through a borrow see the borrowed type (SPEC §6): a
        # `&List[T]` iterates like `List[T]`.
        iter_type = ref_inner(iter_type)
        base, args = split_generic(iter_type)
        if base in ("List", "Slice") and args:
            return args[0]
        if base == "Map" and args:
            return args[0]
        if iter_type == "Str":
            return "Str"
        if iter_type in ("Unknown", "Any"):
            return "Unknown"
        self.err(stmt.iterable, "E1005",
                 f"cannot iterate over {iter_type}")
        return "Unknown"

    # -- match ---------------------------------------------------------------
    def _pattern_type(self, pattern: str, bindings: list[str], subject_type: str, node):
        """Return (can_match, bound types dict)."""
        if pattern == "_":
            return True, {}
        if pattern == "None":
            return base_of(subject_type) == "Option" or subject_type in ("Unknown", "Any"), {}
        for wrapper in ("Some", "Ok", "Err"):
            if pattern.startswith(wrapper + "(") and pattern.endswith(")"):
                inner_base = {"Some": "Option", "Ok": "Result", "Err": "Result"}[wrapper]
                if subject_type in ("Unknown", "Any"):
                    return True, {bindings[0]: "Unknown"} if bindings else {}
                if base_of(subject_type) != inner_base:
                    return False, {}
                _, args = split_generic(subject_type)
                idx = 0 if wrapper in ("Some", "Ok") else 1
                bound = args[idx] if len(args) > idx else "Unknown"
                return True, {bindings[0]: bound} if bindings else {}
        if pattern.startswith('"') and pattern.endswith('"'):
            return subject_type in ("Str", "Unknown", "Any"), {}
        if pattern in ("true", "false"):
            return subject_type in ("Bool", "Unknown", "Any"), {}
        if pattern.lstrip("-").isdigit():
            return subject_type in ("Int", "UInt64", "Unknown", "Any"), {}
        if "(" in pattern:
            variant = pattern[: pattern.index("(")]
            if subject_type in ("Unknown", "Any"):
                return True, {b: "Unknown" for b in bindings}
            if base_of(subject_type) not in self.enums:
                return False, {}
            for vname, vtypes in self.enums[base_of(subject_type)]:
                if vname == variant:
                    return True, {b: t for b, t in zip(bindings, vtypes)}
            return False, {}
        if pattern[:1].isupper():
            if subject_type in ("Unknown", "Any"):
                return True, {}
            if base_of(subject_type) not in self.enums:
                return False, {}
            return any(v == pattern for v, _ in self.enums[base_of(subject_type)]), {}
        # Lowercase identifier: bind pattern, matches anything.
        return True, {pattern: subject_type}

    def _match_is_exhaustive(self, subject_type: str, arms) -> bool:
        if subject_type in ("Unknown", "Any"):
            return True
        patterns = [a.pattern for a in arms]
        if "_" in patterns:
            return True
        # A bare identifier bind pattern matches everything.
        for a in arms:
            if a.pattern[:1].islower() and a.pattern not in (
                    "true", "false") and "(" not in a.pattern \
                    and not a.pattern.startswith('"') \
                    and not a.pattern.lstrip("-").isdigit():
                return True
        base, _ = split_generic(subject_type)
        if base == "Option":
            return "None" in patterns and any(p.startswith("Some(") for p in patterns)
        if base == "Result":
            return any(p.startswith("Ok(") for p in patterns) \
                and any(p.startswith("Err(") for p in patterns)
        if subject_type == "Bool":
            return "true" in patterns and "false" in patterns
        if base in self.enums:
            variants = {v for v, _ in self.enums[base]}
            covered = set()
            for p in patterns:
                covered.add(p.split("(")[0])
            return variants <= covered
        return False

    def _check_match(self, subject, arms, is_expr: bool):
        subject_type = self._expr_type(subject)
        any_can_match = False
        arm_types: list[str] = []
        for arm in arms:
            can_match, bound = self._pattern_type(
                arm.pattern, arm.bindings, subject_type, arm)
            if not can_match:
                self.err(arm, "E1001",
                         f"pattern '{arm.pattern}' can never match "
                         f"a value of type {subject_type}")
            else:
                any_can_match = True
            self._scopes.append(dict(bound))
            self._mutables.append({b: False for b in bound})
            if arm.body_expr is not None:
                arm_types.append(self._expr_type(arm.body_expr))
            else:
                self._check_block(arm.body_stmts)
            self._scopes.pop(); self._mutables.pop()
        if arms and not any_can_match:
            self.err(subject, "E1001",
                     f"no match arm can match a value of type {subject_type}")
        if arms and not self._match_is_exhaustive(subject_type, arms):
            self.warn(subject, "W1001",
                      f"non-exhaustive match on {subject_type}: "
                      f"add a '_' arm")
        if is_expr and arm_types:
            first = arm_types[0]
            for t in arm_types[1:]:
                if not unify(first, t):
                    self.err(subject, "E1001",
                             f"match arms have different types: {first} vs {t}")
                    break
            return first if first != "Unknown" else (
                next((t for t in arm_types if t != "Unknown"), "Unknown"))
        return "()" if not is_expr else "Unknown"

    # -- expressions ---------------------------------------------------------
    def _expr_type(self, node, expected: str | None = None) -> str:
        if isinstance(node, IntLit):
            if expected == "UInt64":
                if node.value < 0 or node.value > UINT64_MAX:
                    self.err(node, "E1001",
                             f"integer literal {node.value} is out of UInt64 range "
                             f"(0..{UINT64_MAX})")
                return "UInt64"
            return "Int"
        if isinstance(node, StrLit):
            return "Str"
        if isinstance(node, BoolLit):
            return "Bool"
        if isinstance(node, ListLit):
            elem_expected = None
            if expected:
                base, args = split_generic(expected)
                if base in ("List", "Slice") and args:
                    elem_expected = args[0]
            elem_types = [self._expr_type(e, expected=elem_expected)
                          for e in node.elements]
            elem = "Unknown"
            for t in elem_types:
                if t != "Unknown":
                    elem = t
                    break
            for t in elem_types:
                if not unify(elem, t):
                    self.err(node, "E1001",
                             f"list elements have different types: {elem} vs {t}")
                    break
            return f"List[{elem}]"
        if isinstance(node, MapLit):
            key_expected = value_expected = None
            if expected:
                base, args = split_generic(expected)
                if base == "Map" and len(args) == 2:
                    key_expected, value_expected = args
            k_types = [self._expr_type(k, expected=key_expected)
                       for k, _ in node.entries]
            v_types = [self._expr_type(v, expected=value_expected)
                       for _, v in node.entries]
            key = next((t for t in k_types if t != "Unknown"), "Unknown")
            val = next((t for t in v_types if t != "Unknown"), "Unknown")
            return f"Map[{key}, {val}]"
        if isinstance(node, Ident):
            t = self.lookup(node.name)
            if t is None:
                if self._permissive_names:
                    return "Unknown"
                self.err(node, "E1002", f"unknown name '{node.name}'")
                return "Unknown"
            return t
        if isinstance(node, Call):
            return self._call_type(node, expected)
        if isinstance(node, MethodCall):
            return self._method_call_type(node, expected)
        if isinstance(node, Field):
            recv = ref_inner(self._expr_type(node.receiver))
            if recv in ("Unknown", "Any"):
                return "Unknown"
            base = base_of(recv)
            if base in self.structs:
                for fname, ftype in self.structs[base]:
                    if fname == node.name:
                        return ftype
                self.err(node, "E1005",
                         f"struct '{base}' has no field '{node.name}'")
                return "Unknown"
            self.err(node, "E1005",
                     f"cannot access field '{node.name}' on {recv}")
            return "Unknown"
        if isinstance(node, Index):
            recv = self._expr_type(node.receiver)
            idx = self._expr_type(node.index)
            return self._index_type(node, recv, idx)
        if isinstance(node, BinOp):
            return self._binop_type(node, expected)
        if isinstance(node, UnaryOp):
            if node.op in ("&", "&mut"):
                inner = self._expr_type(node.operand)
                return f"&mut {inner}" if node.op == "&mut" else f"&{inner}"
            operand = self._expr_type(node.operand)
            if node.op == "!":
                if operand not in ("Bool", "Unknown", "Any"):
                    self.err(node.operand, "E1001",
                             f"'!' requires Bool, got {operand}")
                return "Bool"
            if node.op == "-":
                if operand not in ("Int", "UInt64", "Unknown", "Any"):
                    self.err(node.operand, "E1001",
                             f"unary '-' requires a number, got {operand}")
                return operand
            self.err(node, "E1001", f"unknown unary operator '{node.op}'")
            return "Unknown"
        if isinstance(node, StructLit):
            if node.name not in self.structs:
                self.err(node, "E1002", f"unknown struct '{node.name}'")
                for _, v in node.fields:
                    self._expr_type(v)
                return "Unknown"
            fields = dict(self.structs[node.name])
            seen = set()
            for fname, fexpr in node.fields:
                if fname not in fields:
                    self.err(node, "E1005",
                             f"struct '{node.name}' has no field '{fname}'")
                    self._expr_type(fexpr)
                    continue
                seen.add(fname)
                got = self._expr_type(fexpr, expected=fields[fname])
                if not unify(fields[fname], got):
                    self.err(fexpr, "E1001",
                             f"field '{fname}' of '{node.name}' is "
                             f"{fields[fname]}, got {got}")
            for fname in fields:
                if fname not in seen:
                    self.err(node, "E1001",
                             f"struct literal '{node.name}' is missing field '{fname}'")
            return node.name
        if isinstance(node, EnumLit):
            enum_name = (node.enum_name or "").split("::")[-1]
            if enum_name not in self.enums:
                self.err(node, "E1002", f"unknown enum '{enum_name}'")
                for a in node.args:
                    self._expr_type(a)
                return "Unknown"
            for vname, vtypes in self.enums[enum_name]:
                if vname == node.variant:
                    if len(node.args) != len(vtypes):
                        self.err(node, "E1003",
                                 f"enum variant '{node.variant}' expects "
                                 f"{len(vtypes)} argument(s), got {len(node.args)}")
                    for arg, want in zip(node.args, vtypes):
                        got = self._expr_type(arg, expected=want)
                        if not unify(want, got):
                            self.err(arg, "E1001",
                                     f"enum variant '{node.variant}' argument "
                                     f"is {want}, got {got}")
                    return enum_name
            self.err(node, "E1002",
                     f"enum '{enum_name}' has no variant '{node.variant}'")
            return "Unknown"
        if isinstance(node, SomeExpr):
            inner_expected = None
            if expected:
                base, args = split_generic(expected)
                if base == "Option" and args:
                    inner_expected = args[0]
            inner = self._expr_type(node.value, expected=inner_expected)
            return f"Option[{inner}]"
        if isinstance(node, NoneExpr):
            if expected:
                base, args = split_generic(expected)
                if base == "Option":
                    return expected
            return "Option[Unknown]"
        if isinstance(node, OkExpr):
            t_expected = e_expected = None
            if expected:
                base, args = split_generic(expected)
                if base == "Result" and len(args) == 2:
                    t_expected, e_expected = args
            inner = self._expr_type(node.value, expected=t_expected)
            err_t = e_expected or "Unknown"
            return f"Result[{inner}, {err_t}]"
        if isinstance(node, ErrExpr):
            t_expected = e_expected = None
            if expected:
                base, args = split_generic(expected)
                if base == "Result" and len(args) == 2:
                    t_expected, e_expected = args
            inner = self._expr_type(node.value, expected=e_expected)
            ok_t = t_expected or "Unknown"
            return f"Result[{ok_t}, {inner}]"
        if isinstance(node, MatchExpr):
            return self._check_match(node.subject, node.arms, is_expr=True)
        self.err(node, "E1001", f"unsupported expression {type(node).__name__}")
        return "Unknown"

    def _index_type(self, node, recv: str, idx: str) -> str:
        if recv in ("Unknown", "Any"):
            return "Unknown"
        # Reads through a borrow see the borrowed type (SPEC §6).
        recv = ref_inner(recv)
        base, args = split_generic(recv)
        if base in ("List", "Slice") and args:
            if idx not in ("Int", "UInt64", "Unknown", "Any"):
                self.err(node.index, "E1001",
                         f"list index must be Int, got {idx}")
            return args[0]
        if base == "Map" and len(args) == 2:
            if not unify(args[0], idx):
                self.err(node.index, "E1001",
                         f"map key must be {args[0]}, got {idx}")
            return args[1]
        if recv == "Str":
            if idx not in ("Int", "UInt64", "Unknown", "Any"):
                self.err(node.index, "E1001",
                         f"string index must be Int, got {idx}")
            return "Str"
        self.err(node, "E1005", f"cannot index a value of type {recv}")
        return "Unknown"

    def _binop_type(self, node, expected=None) -> str:
        if node.op == "..":
            left = self._expr_type(node.left)
            right = self._expr_type(node.right)
            if left not in ("Int", "UInt64", "Unknown", "Any") \
                    or right not in ("Int", "UInt64", "Unknown", "Any"):
                self.err(node, "E1001",
                         f"range bounds must be integers, got {left}..{right}")
            return "Range[Int]"
        left = self._expr_type(node.left)
        right = self._expr_type(node.right)
        if node.op in ("&&", "||"):
            if left not in ("Bool", "Unknown", "Any") \
                    or right not in ("Bool", "Unknown", "Any"):
                self.err(node, "E1001",
                         f"'{node.op}' requires Bool operands, got {left} and {right}")
            return "Bool"
        if node.op in ("==", "!="):
            if not unify(left, right):
                self.err(node, "E1001",
                         f"cannot compare {left} with {right}")
            return "Bool"
        if node.op in ("<", "<=", ">", ">="):
            if left not in ("Int", "UInt64", "Str", "Unknown", "Any") \
                    or not unify(left, right):
                self.err(node, "E1001",
                         f"cannot compare {left} with {right} using '{node.op}'")
            return "Bool"
        if node.op == "+":
            if left == "Str" or right == "Str":
                if left != "Str" or right != "Str":
                    # String concat requires both sides Str (use str(x)).
                    if left in ("Str", "Unknown", "Any") and right in ("Str", "Unknown", "Any"):
                        return "Str"
                    self.err(node, "E1001",
                             f"cannot add {left} and {right} (use str(x) to concatenate)")
                    return "Unknown"
                return "Str"
            if left in ("Int", "UInt64") and left == right:
                return left
            if left in ("Unknown", "Any") or right in ("Unknown", "Any"):
                return left if left not in ("Unknown", "Any") else right
            self.err(node, "E1001", f"cannot add {left} and {right}")
            return "Unknown"
        if node.op in ("-", "*", "/", "%"):
            if left in ("Int", "UInt64") and left == right:
                return left
            if left in ("Unknown", "Any") or right in ("Unknown", "Any"):
                return left if left not in ("Unknown", "Any") else right
            self.err(node, "E1001",
                     f"'{node.op}' requires matching numeric operands, got {left} and {right}")
            return "Unknown"
        self.err(node, "E1001", f"unknown operator '{node.op}'")
        return "Unknown"

    # -- calls ---------------------------------------------------------------
    def resolve_callee(self, name: str):
        """Return (param types, return type, effects) or None if unknown."""
        if name in BUILTIN_SIGS:
            params, ret, effects = BUILTIN_SIGS[name]
            return list(params), ret, set(effects)
        if name in self.functions:
            sig = self.functions[name]
            return [t for _, t in sig.params], sig.ret, set(sig.effects)
        if name in STD_BUILTINS:
            rec = STD_BUILTINS[name]
            return list(rec["params"]), rec["ret"], set(rec["effects"])
        # Unqualified name resolved through an imported std module.
        for use in self.uses:
            if use.startswith("std::"):
                qualified = f"{use}::{name}"
                if qualified in STD_BUILTINS:
                    rec = STD_BUILTINS[qualified]
                    return list(rec["params"]), rec["ret"], set(rec["effects"])
        return None

    def _check_call_args(self, node, param_types, arg_nodes):
        if len(arg_nodes) != len(param_types):
            self.err(node, "E1003",
                     f"call to '{getattr(node, 'callee', 'method')}' expects "
                     f"{len(param_types)} argument(s), got {len(arg_nodes)}")
        mapping: dict[str, str] = {}
        for i, arg in enumerate(arg_nodes):
            if i >= len(param_types):
                self._expr_type(arg)
                continue
            want = substitute(param_types[i], mapping)
            got = self._expr_type(arg, expected=want if want not in ("T", "K", "V", "E") else None)
            bind_type_vars(param_types[i], got, mapping)
            want = substitute(param_types[i], mapping)
            if is_ref(want) and is_ref(got) and is_mut_ref(want) != is_mut_ref(got):
                self.err(arg, "E1001",
                         f"argument {i + 1}: expected {want}, got {got} "
                         f"(&mut may not be used where & is expected, and vice versa)")
            elif not unify(want, got):
                self.err(arg, "E1001",
                         f"argument {i + 1}: expected {want}, got {got}")
        return mapping

    def _call_type(self, node: Call, expected=None) -> str:
        resolved = self.resolve_callee(node.callee)
        if resolved is None:
            for arg in node.args:
                self._expr_type(arg)
            self.err(node, "E1002", f"unknown function '{node.callee}'")
            return "Unknown"
        param_types, ret, _effects = resolved
        mapping = self._check_call_args(node, param_types, node.args)
        if self._current_fn is not None and node.callee == self._current_fn.name \
                and self._current_fn.node is not None \
                and getattr(self._current_fn.node, "decreases", None) is None:
            self.warn(node, "W1003",
                      f"recursive call to '{node.callee}' without a decreases annotation")
        return substitute(ret, mapping)

    def _method_call_type(self, node: MethodCall, expected=None) -> str:
        recv = self._expr_type(node.receiver)
        name = node.name
        if recv in ("Unknown", "Any"):
            for arg in node.args:
                self._expr_type(arg)
            return "Unknown"
        base, args = split_generic(recv)
        if name == "len":
            if node.args:
                self.err(node, "E1003", "len() takes no arguments")
            return "Int"
        if base in ("List", "Slice"):
            elem = args[0] if args else "Unknown"
            if name == "push":
                if len(node.args) != 1:
                    self.err(node, "E1003", "push() expects 1 argument")
                elif node.args:
                    got = self._expr_type(node.args[0], expected=elem)
                    if not unify(elem, got):
                        self.err(node.args[0], "E1001",
                                 f"push() expects {elem}, got {got}")
                return "()"
            if name == "pop":
                if node.args:
                    self.err(node, "E1003", "pop() takes no arguments")
                return elem
            if name == "contains":
                if len(node.args) != 1:
                    self.err(node, "E1003", "contains() expects 1 argument")
                elif node.args:
                    got = self._expr_type(node.args[0], expected=elem)
                    if not unify(elem, got):
                        self.err(node.args[0], "E1001",
                                 f"contains() expects {elem}, got {got}")
                return "Bool"
        if base == "Map":
            if name == "contains":
                return "Bool"
            if name in ("keys", "values"):
                return "List[Unknown]"
        if recv == "Str" and name == "len":
            return "Int"
        # Struct/enum method: Type::name resolved as an impl method.
        qname = f"{base}::{name}"
        if qname in self.functions:
            sig = self.functions[qname]
            mapping = self._check_call_args(
                node, [t for _, t in sig.params], node.args)
            return substitute(sig.ret, mapping)
        for arg in node.args:
            self._expr_type(arg)
        self.err(node, "E1005",
                 f"type {recv} has no method '{name}'")
        return "Unknown"


def check_program(program, filename: str = "<unknown>") -> list[Diagnostic]:
    return TypeChecker(program, filename).check()


def type_check_source(source: str, filename: str = "<unknown>") -> list[Diagnostic]:
    from .parser import parse_source

    try:
        program = parse_source(source, filename)
    except Exception:
        return []
    return check_program(program, filename)
