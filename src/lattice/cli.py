"""CLI for Lattice: `lat` (SPEC §1). Original work by SLRB Labs.

Subcommands: --version, init, check, run, build, test, fmt, doc,
proof (update|check|inspect), serve.

Phase 1: check = parse + report syntax errors only (type/borrow/effects/
verifier are TODO hooks in pipeline.py); run = minimal interpreter;
build = minimal Python translation; fmt works end-to-end; proof works
with status "unknown" (no verifier yet); test/doc/serve are stubs that
exit 2. Nothing here crashes with a traceback on valid input.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import BANNER, __version__
from .diagnostics import Diagnostic, has_errors, render_diagnostics
from .formatter import format_source
from .interpreter import Interpreter, RuntimeError_
from .lexer import LatticeError
from .parser import parse_source
from .pipeline import check_source
from .transpile import transpile_program

NOT_IMPLEMENTED_MSG = "not yet implemented in Phase 1"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _collect_diagnostics(paths: list[Path]) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for path in paths:
        if not path.exists():
            diagnostics.append(Diagnostic(
                file=str(path), line=1, col=1, code="E0001",
                severity="error", message=f"file not found: {path}"))
            continue
        try:
            source = _read(path)
        except OSError as exc:
            diagnostics.append(Diagnostic(
                file=str(path), line=1, col=1, code="E0001",
                severity="error", message=str(exc)))
            continue
        diagnostics.extend(check_source(source, str(path)))
    return diagnostics


def _print_diagnostics(diagnostics: list[Diagnostic], fmt: str) -> None:
    text = render_diagnostics(diagnostics, fmt=fmt)
    if text:
        print(text)


# ---------------------------------------------------------------------------
# subcommands
# ---------------------------------------------------------------------------

def cmd_check(args) -> int:
    paths = [Path(p) for p in args.files]
    diagnostics = _collect_diagnostics(paths)
    _print_diagnostics(diagnostics, args.format)
    if has_errors(diagnostics):
        return 1
    if args.format != "json":
        for path in paths:
            print(f"{path}: ok")
    return 0


def cmd_run(args) -> int:
    path = Path(args.file)
    if not path.exists():
        print(f"lat: file not found: {path}", file=sys.stderr)
        return 2
    source = _read(path)
    try:
        program = parse_source(source, str(path))
    except LatticeError as err:
        print(err.to_diagnostic().render_text(), file=sys.stderr)
        return 1
    interp = Interpreter(program, str(path))
    try:
        interp.run_main(list(args.args or []))
    except RuntimeError_ as err:
        span = err.span
        where = f"{path}:{span.line}:{span.col}" if span else str(path)
        print(f"{where}: runtime error: {err.message}", file=sys.stderr)
        print("Lattice stack trace:", file=sys.stderr)
        print(f"  at main ({where})", file=sys.stderr)
        return 1
    return 0


def cmd_build(args) -> int:
    path = Path(args.file)
    if not path.exists():
        print(f"lat: file not found: {path}", file=sys.stderr)
        return 2
    source = _read(path)
    try:
        program = parse_source(source, str(path))
    except LatticeError as err:
        print(err.to_diagnostic().render_text(), file=sys.stderr)
        return 1
    try:
        code = transpile_program(program, source_name=path.name)
    except (TypeError, ValueError) as exc:
        print(f"lat: build failed: {exc}", file=sys.stderr)
        return 1
    out = Path(args.output) if args.output else path.with_suffix(".py")
    out.write_text(code, encoding="utf-8")
    print(f"wrote {out}")
    return 0


def cmd_fmt(args) -> int:
    paths = [Path(p) for p in args.files]
    failed = False
    for path in paths:
        if not path.exists():
            print(f"lat: file not found: {path}", file=sys.stderr)
            failed = True
            continue
        source = _read(path)
        try:
            formatted = format_source(source, str(path))
        except LatticeError as err:
            print(err.to_diagnostic().render_text(), file=sys.stderr)
            failed = True
            continue
        if args.check:
            if formatted != source:
                print(f"{path}: would reformat")
                failed = True
        else:
            path.write_text(formatted, encoding="utf-8")
            print(f"formatted {path}")
    return 1 if failed else 0


def cmd_init(args) -> int:
    root = Path(args.name)
    if root.exists():
        print(f"lat: {root} already exists", file=sys.stderr)
        return 2
    (root / "src").mkdir(parents=True)
    (root / "lattice.toml").write_text(
        "[package]\n"
        f'name = "{args.name}"\n'
        'version = "0.1.0"\n'
        'authors = ["Bhanu Prakash Bathini <Bbathini57@gmail.com>"]\n'
        "\n[dependencies]\n",
        encoding="utf-8",
    )
    (root / "src" / "main.lat").write_text(
        'fn main() effects { io } {\n    print("Hello, Lattice!")\n}\n',
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        f"# {args.name}\n\nA Lattice program, by SLRB Labs.\n",
        encoding="utf-8",
    )
    print(f"created {root}")
    return 0


def cmd_stub(args) -> int:
    print(f"lat: {args._command} {NOT_IMPLEMENTED_MSG}", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# proof (SPEC §9) — Phase 1: hash chain + contract inventory, status
# "unknown" (no verifier yet; verifier workstream fills in the status).
# ---------------------------------------------------------------------------

def _proof_path(source_path: Path) -> Path:
    return source_path.with_suffix(source_path.suffix + ".latproof")


def _contract_names(program) -> list[str]:
    names = [it.name for it in program.items if type(it).__name__ == "Contract"]
    # Also count contracts referenced by fns.
    for it in program.items:
        if type(it).__name__ == "FnDef" and it.contract_name:
            if it.contract_name not in names:
                names.append(it.contract_name)
    return names


def _unsafe_count(program) -> int:
    count = 0

    def walk(stmts):
        nonlocal count
        for stmt in stmts or []:
            if type(stmt).__name__ == "UnsafeBlock":
                count += 1
                walk(stmt.body)
            for attr in ("then_body", "else_body", "body"):
                body = getattr(stmt, attr, None)
                if isinstance(body, list) and body and type(body[0]).__name__ != "Param":
                    walk(body)

    for item in program.items:
        if type(item).__name__ == "FnDef":
            walk(item.body)
        elif type(item).__name__ == "ImplDef":
            for method in item.methods:
                walk(method.body)
    return count


def _build_proof(source_path: Path, program, prev_hash: str) -> dict:
    source = _read(source_path)
    sha = hashlib.sha256(source.encode()).hexdigest()
    unsafe_count = _unsafe_count(program)
    checked_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    contracts = [
        {"name": name, "status": "unknown", "method": "none",
         "unsafe_count": unsafe_count, "checked_at": checked_at}
        for name in _contract_names(program)
    ]
    body = {
        "format": "lattice-proof/1",
        "source": source_path.name,
        "source_sha256": sha,
        "contracts": contracts,
        "prev_hash": prev_hash,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    body["hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return body


def cmd_proof(args) -> int:
    if args.proof_cmd == "update":
        failed = False
        for raw in args.files:
            path = Path(raw)
            if not path.exists():
                print(f"lat: file not found: {path}", file=sys.stderr)
                failed = True
                continue
            try:
                program = parse_source(_read(path), str(path))
            except LatticeError as err:
                print(err.to_diagnostic().render_text(), file=sys.stderr)
                failed = True
                continue
            proof_path = _proof_path(path)
            prev_hash = "0" * 64
            if proof_path.exists():
                try:
                    prev_hash = json.loads(proof_path.read_text())["hash"]
                except (ValueError, KeyError):
                    prev_hash = "0" * 64
            proof = _build_proof(path, program, prev_hash)
            proof_path.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
            print(f"wrote {proof_path}")
        return 1 if failed else 0

    if args.proof_cmd == "check":
        failed = False
        for raw in args.files:
            path = Path(raw)
            proof_path = _proof_path(path)
            if not path.exists() or not proof_path.exists():
                print(f"lat: missing source or proof file for {path}", file=sys.stderr)
                failed = True
                continue
            try:
                proof = json.loads(proof_path.read_text())
                program = parse_source(_read(path), str(path))
            except (ValueError, LatticeError) as exc:
                print(f"lat: {path}: {exc}", file=sys.stderr)
                failed = True
                continue
            sha = hashlib.sha256(_read(path).encode()).hexdigest()
            if proof.get("source_sha256") != sha:
                print(f"{path}: source hash mismatch (source changed since proof)",
                      file=sys.stderr)
                failed = True
                continue
            body = {k: v for k, v in proof.items() if k != "hash"}
            canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
            if hashlib.sha256(canonical.encode()).hexdigest() != proof.get("hash"):
                print(f"{path}: proof hash chain mismatch", file=sys.stderr)
                failed = True
                continue
            bad = [c for c in proof.get("contracts", []) if c.get("status") == "failed"]
            if bad:
                print(f"{path}: failed contract(s): " +
                      ", ".join(c["name"] for c in bad), file=sys.stderr)
                failed = True
                continue
            print(f"{path}: proof ok")
        return 1 if failed else 0

    if args.proof_cmd == "inspect":
        failed = False
        for raw in args.files:
            path = Path(raw)
            proof_path = _proof_path(path)
            if not proof_path.exists():
                print(f"lat: no proof file for {path} (run 'lat proof update' first)",
                      file=sys.stderr)
                failed = True
                continue
            proof = json.loads(proof_path.read_text())
            print(f"{path}:")
            print(f"  format: {proof.get('format')}")
            print(f"  source_sha256: {proof.get('source_sha256')}")
            print(f"  prev_hash: {proof.get('prev_hash')}")
            print(f"  hash: {proof.get('hash')}")
            for contract in proof.get("contracts", []):
                print(f"  contract {contract['name']}: {contract['status']} "
                      f"(method={contract['method']}, "
                      f"unsafe_count={contract['unsafe_count']})")
            if not proof.get("contracts"):
                print("  (no contracts)")
        return 1 if failed else 0

    print("lat: unknown proof subcommand", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lat",
        description="Lattice 0.1.0 — by SLRB Labs",
    )
    parser.add_argument("--version", action="store_true",
                        help="print the Lattice version")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("init", help="scaffold a new Lattice package")
    p.add_argument("name")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("check", help="check source files for errors")
    p.add_argument("files", nargs="+")
    p.add_argument("--format", choices=["text", "json"], default="text")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("run", help="run a Lattice program")
    p.add_argument("file")
    p.add_argument("args", nargs="*")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("build", help="translate a Lattice file to Python")
    p.add_argument("file")
    p.add_argument("-o", "--output", default=None)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("test", help="run tests (not yet implemented in Phase 1)")
    p.add_argument("dir", nargs="?", default=".")
    p.add_argument("extra", nargs="*")
    p.set_defaults(func=cmd_stub, _command="test")

    p = sub.add_parser("fmt", help="format Lattice source files")
    p.add_argument("files", nargs="+")
    p.add_argument("--check", action="store_true",
                   help="report files that would change, do not write")
    p.set_defaults(func=cmd_fmt)

    p = sub.add_parser("doc", help="generate docs (not yet implemented in Phase 1)")
    p.add_argument("files", nargs="+")
    p.set_defaults(func=cmd_stub, _command="doc")

    p = sub.add_parser("serve", help="playground API server (not yet implemented in Phase 1)")
    p.add_argument("--port", type=int, default=18770)
    p.set_defaults(func=cmd_stub, _command="serve")

    p = sub.add_parser("proof", help="manage .latproof proof files")
    proof_sub = p.add_subparsers(dest="proof_cmd", required=True)
    for name in ("update", "check", "inspect"):
        sp = proof_sub.add_parser(name)
        sp.add_argument("files", nargs="+")
    p.set_defaults(func=cmd_proof)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(BANNER)
        return 0
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except LatticeError as err:
        print(err.to_diagnostic().render_text(), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
