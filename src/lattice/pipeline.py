"""Pipeline shim for Lattice (Phase 1).

`check` / `run` / `build` are wired through here so the other
workstreams (type checker, borrow checker, effect checker, verifier,
full transpiler) can plug in later without changing the CLI.

Phase 1 reality:
- check = parse only (syntax). Type/borrow/effects/verifier are TODO hooks
  below and are NOT run yet; they must never crash valid input.
- run  = minimal tree-walking interpreter (interpreter.py).
- build = minimal Python translation (transpile.py) — hello-world runnable;
  the full transpiler (contracts as asserts, UInt64 wrapper, Option/Result
  classes) is a later workstream.
"""

from __future__ import annotations

from .diagnostics import Diagnostic
from .lexer import LatticeError
from .parser import parse_source


def check_source(source: str, filename: str) -> list[Diagnostic]:
    """Parse-only check. Returns diagnostics (empty = syntax OK)."""
    try:
        parse_source(source, filename)
    except LatticeError as err:
        return [err.to_diagnostic()]
    diagnostics: list[Diagnostic] = []
    diagnostics.extend(type_check_hook(source, filename))
    diagnostics.extend(borrow_check_hook(source, filename))
    diagnostics.extend(effect_check_hook(source, filename))
    diagnostics.extend(verify_hook(source, filename))
    return diagnostics


# ---------------------------------------------------------------------------
# TODO hooks for the other workstreams. Each returns a (possibly empty)
# diagnostic list and must never raise on valid input.
# ---------------------------------------------------------------------------

def type_check_hook(source: str, filename: str) -> list[Diagnostic]:
    # TODO (type-checker workstream): bidirectional inference, mismatches,
    # arity errors, unknown names, indexing, &/&mut misuse.
    return []


def borrow_check_hook(source: str, filename: str) -> list[Diagnostic]:
    # TODO (borrow-checker workstream): use-after-move E2001, conflicting
    # borrows E2002.
    return []


def effect_check_hook(source: str, filename: str) -> list[Diagnostic]:
    # TODO (effect-checker workstream): callee effects must be a subset of
    # the caller's declared effects; print/net in a pure fn is E3001.
    return []


def verify_hook(source: str, filename: str) -> list[Diagnostic]:
    # TODO (verifier workstream): Z3 / fallback contract verification.
    return []
