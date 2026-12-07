"""Real effect checker for Lattice (SPEC §8).

Original work by SLRB Labs.

Builds the call graph (user functions, method calls, and std builtins
with their declared effects) and requires that every call's callee
effects be a subset of the caller's declared effects — transitively,
through the call graph, so a pure function may not call a helper that
prints, even indirectly.

Rules:
- Builtin effects: ``print`` io; ``push``/``pop`` alloc; ``sha256``,
  ``len``/``str``, ``contains``/``keys``/``values`` pure; ``assert``
  none. Std builtins use the effects declared in
  :mod:`lattice.stdlib_py` (``std::sha256::hex`` pure,
  ``std::sort::sort_ints`` alloc, ...).
- A fn's declared effects are its ``effects {...}`` clause plus any
  effects declared on its ``contract``. ``main`` defaults to
  ``effects {io}`` when it declares none (documented default: the
  entry point is expected to do I/O); every other fn defaults to ``{}``
  (pure).
- Violation: error E3001 naming the callee and the missing effect(s),
  at the call site.
- ``unsafe`` blocks do NOT silence effect errors.
- Unknown callee: not an effect error — the type checker reports it
  (E1002) and the effect checker skips it.
- Recursive / mutually recursive calls are handled by a fixpoint
  iteration over the call graph.
"""

from __future__ import annotations

from .ast_nodes import (
    Call, ExprStmt, FnDef, MethodCall, Use,
)
from .checker import BUILTIN_SIGS
from .diagnostics import Diagnostic
from .stdlib_py import BUILTINS as STD_BUILTINS


def _walk_nodes(node):
    if node is None or isinstance(node, (str, int, bool)):
        return
    if isinstance(node, (list, tuple)):
        for item in node:
            yield from _walk_nodes(item)
        return
    if hasattr(node, "__dataclass_fields__"):
        yield node
        for fname in node.__dataclass_fields__:
            if fname == "span":
                continue
            yield from _walk_nodes(getattr(node, fname))


class EffectChecker:
    def __init__(self, program, filename: str = "<unknown>"):
        self.program = program
        self.filename = filename
        self.diagnostics: list[Diagnostic] = []
        self.declared: dict[str, set[str]] = {}   # fn name -> declared effects
        self.calls: dict[str, list] = {}          # fn name -> [(callee, node)]
        self.uses: list[str] = []
        self.contract_effects: dict[str, set[str]] = {}

    def err(self, node, code: str, message: str):
        span = getattr(node, "span", None)
        self.diagnostics.append(Diagnostic(
            file=self.filename,
            line=span.line if span else 1,
            col=span.col if span else 1,
            code=code, severity="error", message=message))

    # -- entry -------------------------------------------------------------
    def check(self) -> list[Diagnostic]:
        fns: list[FnDef] = []
        for item in self.program.items:
            kind = type(item).__name__
            if kind == "Use":
                self.uses.append(item.path)
            elif kind == "Contract":
                self.contract_effects[item.name] = set(item.effects or [])
            elif kind == "FnDef":
                fns.append(item)
            elif kind == "ImplDef":
                for method in item.methods:
                    fns.append(method)
                    # Qualified name for call-graph purposes.
                    method._qualified_name = f"{item.name}::{method.name}"  # noqa: SLF001
        for fn in fns:
            name = getattr(fn, "_qualified_name", fn.name)
            declared = set(fn.effects or [])
            if fn.contract_name and fn.contract_name in self.contract_effects:
                declared |= self.contract_effects[fn.contract_name]
            if fn.name == "main" and not declared:
                declared = {"io"}
            self.declared[name] = declared
            self.calls[name] = self._collect_calls(fn)
        # Fixpoint: required[name] = union of direct callee effects +
        # required effects of user-fn callees (transitive).
        required: dict[str, set[str]] = {name: set() for name in self.calls}
        direct: dict[str, set[str]] = {name: set() for name in self.calls}
        for name, call_list in self.calls.items():
            for callee, _node in call_list:
                eff = self._callee_effects(callee)
                if eff is not None:
                    direct[name] |= eff
        for _ in range(len(self.calls) + 2):
            changed = False
            for name, call_list in self.calls.items():
                new = set(direct[name])
                for callee, _node in call_list:
                    if callee in required:
                        new |= required[callee]
                if new != required[name]:
                    required[name] = new
                    changed = True
            if not changed:
                break
        # Report per call site: the callee's full (transitive) effects
        # must be a subset of the caller's declared effects.
        for name, call_list in self.calls.items():
            declared = self.declared.get(name, set())
            for callee, node in call_list:
                eff = self._callee_effects(callee)
                if eff is None:
                    continue  # unknown callee: type checker's error
                if callee in required:
                    eff = set(eff) | required[callee]
                missing = eff - declared
                if missing:
                    self.err(node, "E3001",
                             f"call to '{callee}' requires effect(s) "
                             f"{sorted(missing)} which function '{name}' "
                             f"does not declare (declared: "
                             f"{sorted(declared) or ['<none>']})")
        return self.diagnostics

    # -- helpers ------------------------------------------------------------
    def _collect_calls(self, fn) -> list:
        calls = []
        for node in _walk_nodes(fn.body):
            if isinstance(node, Call):
                calls.append((self._resolve(node.callee), node))
            elif isinstance(node, MethodCall):
                # Method calls: only the known builtins carry effects.
                if node.name in ("push", "pop"):
                    calls.append((node.name, node))
                elif node.name in ("len", "contains"):
                    calls.append((node.name, node))
        return calls

    def _resolve(self, callee: str) -> str:
        if callee in BUILTIN_SIGS or callee in self.declared \
                or callee in STD_BUILTINS:
            return callee
        for use in self.uses:
            if use.startswith("std::"):
                qualified = f"{use}::{callee}"
                if qualified in STD_BUILTINS:
                    return qualified
        return callee

    def _callee_effects(self, callee: str):
        if callee in BUILTIN_SIGS:
            return set(BUILTIN_SIGS[callee][2])
        if callee in STD_BUILTINS:
            return set(STD_BUILTINS[callee]["effects"])
        if callee in self.declared:
            return set(self.declared[callee])
        return None


def effect_check_program(program, filename: str = "<unknown>") -> list[Diagnostic]:
    return EffectChecker(program, filename).check()


def effect_check_source(source: str, filename: str = "<unknown>") -> list[Diagnostic]:
    from .parser import parse_source

    try:
        program = parse_source(source, filename)
    except Exception:
        return []
    return effect_check_program(program, filename)
