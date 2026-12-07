"""Diagnostics for Lattice (SPEC §13).

Text form:  ``file.lat:3:5: error[E1001]: message``
JSON form:  ``{"diagnostics": [...], "ok": bool}``
Exit codes: 0 ok, 1 check/verify failure, 2 usage error.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass


@dataclass
class Diagnostic:
    file: str
    line: int
    col: int
    code: str
    severity: str  # "error" | "warning"
    message: str

    def render_text(self) -> str:
        return f"{self.file}:{self.line}:{self.col}: {self.severity}[{self.code}]: {self.message}"

    def to_dict(self) -> dict:
        return asdict(self)


def render_diagnostics(diagnostics: list[Diagnostic], fmt: str = "text") -> str:
    """Render a diagnostic list. fmt is 'text' or 'json'."""
    if fmt == "json":
        ok = not any(d.severity == "error" for d in diagnostics)
        return json.dumps(
            {"diagnostics": [d.to_dict() for d in diagnostics], "ok": ok},
            indent=2,
        )
    return "\n".join(d.render_text() for d in diagnostics)


def diagnostics_to_json(diagnostics: list[Diagnostic]) -> str:
    return render_diagnostics(diagnostics, fmt="json")


def has_errors(diagnostics: list[Diagnostic]) -> bool:
    return any(d.severity == "error" for d in diagnostics)
