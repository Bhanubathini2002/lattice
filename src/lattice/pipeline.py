"""Pipeline for Lattice (Phase 2).

``check`` runs parse -> type -> borrow -> effects and reports ALL
diagnostics; the verifier hook (Phase 3) adds contract verification
diagnostics (E4001-E4003). ``run`` / ``build`` delegate to the
interpreter / transpiler. Each checker is wrapped so a checker bug
never crashes ``lat check`` on valid input: it is reported as a
warning diagnostic instead.
"""

from __future__ import annotations

from .borrow import borrow_check_program
from .checker import check_program
from .diagnostics import Diagnostic
from .effects import effect_check_program
from .lexer import LatticeError
from .parser import parse_source


def _run_checker(fn, program, filename: str, label: str) -> list[Diagnostic]:
    try:
        return list(fn(program, filename))
    except Exception as exc:  # pragma: no cover - defensive
        return [Diagnostic(file=filename, line=1, col=1, code="W0001",
                           severity="warning",
                           message=f"{label} checker internal error: {exc}")]


def check_source(source: str, filename: str) -> list[Diagnostic]:
    """Parse, then run type / borrow / effect checkers. Empty = OK."""
    try:
        program = parse_source(source, filename)
    except LatticeError as err:
        return [err.to_diagnostic()]
    diagnostics: list[Diagnostic] = []
    diagnostics.extend(_run_checker(check_program, program, filename, "type"))
    diagnostics.extend(_run_checker(borrow_check_program, program, filename, "borrow"))
    diagnostics.extend(_run_checker(effect_check_program, program, filename, "effect"))
    diagnostics.extend(verify_hook(source, filename))
    return diagnostics


# ---------------------------------------------------------------------------
# Backwards-compatible hooks (parse the source themselves).
# ---------------------------------------------------------------------------

def type_check_hook(source: str, filename: str) -> list[Diagnostic]:
    from .checker import type_check_source

    return type_check_source(source, filename)


def borrow_check_hook(source: str, filename: str) -> list[Diagnostic]:
    from .borrow import borrow_check_source

    return borrow_check_source(source, filename)


def effect_check_hook(source: str, filename: str) -> list[Diagnostic]:
    from .effects import effect_check_source

    return effect_check_source(source, filename)


def verify_hook(source: str, filename: str) -> list[Diagnostic]:
    # Verifier workstream (Phase 3): Z3 / fallback contract verification.
    # Never raises: a verifier bug must not break `lat check`.
    try:
        from .parser import parse_source as _parse
        from .verifier import results_to_diagnostics, verify_program
        program = _parse(source, filename)
        return results_to_diagnostics(verify_program(program, filename), filename)
    except Exception as exc:  # noqa: BLE001 - hook must never crash check
        return [Diagnostic(file=filename, line=1, col=1, code="E4002",
                           severity="warning",
                           message=f"verifier unavailable: {exc}")]
