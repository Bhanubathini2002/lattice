"""CLI for Lattice: `lat` (SPEC §1). Original work by SLRB Labs.

Subcommands: --version, init, check, run, build, test, fmt, doc,
proof (update|check|inspect), serve.

Phase 1: check = parse + report syntax errors only (type/borrow/effects/
verifier are TODO hooks in pipeline.py); run = minimal interpreter;
build = minimal Python translation; fmt works end-to-end; proof works
with status "unknown" (no verifier yet); test/doc/serve are stubs that
exit 2. Nothing here crashes with a traceback on valid input.

Phase 3: proof is verifier-backed (see proof.py) and `lat serve` runs
the playground API (see serve.py); the verifier is wired into `lat check`
via pipeline.verify_hook. test/doc remain stubs.
"""

from __future__ import annotations

import argparse
import sys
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
        unsafe = [d for d in diagnostics if d.code == "E4003"]
        if unsafe:
            print(f"warning: {len(unsafe)} contract(s) skipped: function(s) "
                  f"contain unsafe block(s) (see E4003 above)")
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
# proof (SPEC §9) — real verifier-backed certificates in proof.py.
# File format is unchanged from Phase 1, so Phase 1 proof files stay valid.
# ---------------------------------------------------------------------------

def cmd_proof(args) -> int:
    from . import proof as proof_lib

    if args.proof_cmd == "update":
        failed = False
        for raw in args.files:
            path = Path(raw)
            if not path.exists():
                print(f"lat: file not found: {path}", file=sys.stderr)
                failed = True
                continue
            try:
                _, proof_path = proof_lib.update_proof(path)
            except LatticeError as err:
                print(err.to_diagnostic().render_text(), file=sys.stderr)
                failed = True
                continue
            print(f"wrote {proof_path}")
        return 1 if failed else 0

    if args.proof_cmd == "check":
        failed = False
        for raw in args.files:
            path = Path(raw)
            problems = proof_lib.check_proof(path)
            errors = [m for m in problems if not m.startswith("warning: ")]
            warnings = [m for m in problems if m.startswith("warning: ")]
            for message in warnings:
                print(message)
            for message in errors:
                print(message, file=sys.stderr)
            if errors:
                failed = True
            elif not problems:
                print(f"{path}: proof ok")
        return 1 if failed else 0

    if args.proof_cmd == "inspect":
        failed = False
        for raw in args.files:
            path = Path(raw)
            try:
                print(proof_lib.inspect_proof(path))
            except (OSError, ValueError) as exc:
                print(f"lat: no proof file for {path} "
                      f"(run 'lat proof update' first): {exc}", file=sys.stderr)
                failed = True
                continue
        return 1 if failed else 0

    print("lat: unknown proof subcommand", file=sys.stderr)
    return 2


def cmd_serve(args) -> int:
    from .serve import serve

    serve(args.port)
    return 0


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

    p = sub.add_parser("serve", help="playground API server (SPEC §16)")
    p.add_argument("--port", type=int, default=18770)
    p.set_defaults(func=cmd_serve)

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
