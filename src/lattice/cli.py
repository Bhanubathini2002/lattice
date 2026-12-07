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

Phase 4: `lat test` (discover + run `*_test.lat` / `tests/*.lat` files
in-process) and `lat doc` (Markdown per .lat file) are implemented.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import BANNER, __version__
from .diagnostics import Diagnostic, has_errors, render_diagnostics
from .formatter import format_expr, format_source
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
# `lat test` (SPEC §1, Phase 4)
# ---------------------------------------------------------------------------

def _discover_test_files(target: Path) -> list[Path]:
    """Test files under ``target``: ``*.lat`` at the top level plus
    ``*_test.lat`` anywhere below it (deduped, sorted)."""
    found: dict[str, Path] = {}
    if target.is_file():
        if target.suffix == ".lat":
            found[str(target)] = target
        return sorted(found.values())
    if not target.is_dir():
        return []
    for path in sorted(target.glob("*.lat")):
        found[str(path)] = path
    for path in sorted(target.rglob("*_test.lat")):
        found[str(path)] = path
    return sorted(found.values())


def _run_test_file(path: Path) -> tuple[int, int, list[str]]:
    """Run one Lattice test file in-process.

    Returns (passed, failed, lines): every ``fn test_<name>()`` is
    executed via the interpreter; an assertion failure (or any runtime
    error) is a FAIL carrying the runtime message. A file that does not
    parse counts as one failure.
    """
    lines: list[str] = []
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        return 0, 1, [f"FAIL {path}: cannot read file: {exc}"]
    try:
        program = parse_source(source, str(path))
    except LatticeError as err:
        return 0, 1, [f"FAIL {path}: {err.to_diagnostic().render_text()}"]
    test_fns = [item for item in program.items
                if type(item).__name__ == "FnDef"
                and item.name.startswith("test_")]
    if not test_fns:
        return 0, 0, []
    interp = Interpreter(program, str(path))
    passed = failed = 0
    for fn in test_fns:
        try:
            interp.call_fn(fn, [])
        except RuntimeError_ as err:
            failed += 1
            lines.append(f"FAIL {fn.name}: {err.message}")
        except Exception as exc:  # noqa: BLE001 - a test bug is a FAIL
            failed += 1
            lines.append(f"FAIL {fn.name}: {type(exc).__name__}: {exc}")
        else:
            passed += 1
            lines.append(f"PASS {fn.name}")
    return passed, failed, lines


def cmd_test(args) -> int:
    target_arg = args.target
    if target_arg is None:
        tests_dir = Path("tests")
        has_lat = tests_dir.is_dir() and any(tests_dir.rglob("*.lat"))
        target = tests_dir if has_lat else Path(".")
    else:
        target = Path(target_arg)
    if not target.exists():
        print(f"lat: no such file or directory: {target}", file=sys.stderr)
        return 2
    files = _discover_test_files(target)
    if not files:
        print(f"lat: no test files found under {target}", file=sys.stderr)
        return 2
    total_passed = total_failed = total_tests = 0
    for path in files:
        passed, failed, lines = _run_test_file(path)
        for line in lines:
            print(line)
        total_passed += passed
        total_failed += failed
        total_tests += passed + failed
    print(f"{total_passed} passed, {total_failed} failed, "
          f"{total_tests} test(s) in {len(files)} file(s)")
    if total_tests == 0:
        print("lat: no test functions found", file=sys.stderr)
        return 1
    return 0 if total_failed == 0 else 1


# ---------------------------------------------------------------------------
# `lat doc` (SPEC §1, Phase 4)
# ---------------------------------------------------------------------------

def _contract_text(contract) -> str:
    parts = []
    if contract.requires is not None:
        parts.append(f"requires {format_expr(contract.requires)}")
    if contract.ensures is not None:
        parts.append(f"ensures {format_expr(contract.ensures)}")
    if contract.terminates is not None:
        parts.append(f"terminates decreases {format_expr(contract.terminates)}")
    if contract.effects:
        parts.append("effects { " + ", ".join(contract.effects) + " }")
    return "\n".join(parts)


def _fn_doc(fn, contracts: dict) -> list[str]:
    lines = []
    pub = "pub " if fn.is_pub else ""
    params = ", ".join(f"{p.name}: {p.type}" for p in fn.params)
    sig = f"{pub}fn {fn.name}({params})"
    if fn.ret_type:
        sig += f" -> {fn.ret_type}"
    if fn.effects:
        sig += " effects { " + ", ".join(fn.effects) + " }"
    if fn.contract_name:
        sig += f" contract {fn.contract_name}"
    lines.append(f"### `{fn.name}`")
    lines.append("")
    lines.append("```lat")
    lines.append(sig)
    lines.append("```")
    lines.append("")
    if fn.contract_name and fn.contract_name in contracts:
        lines.append(f"Contract `{fn.contract_name}`:")
        lines.append("")
        lines.append("```lat")
        lines.append(_contract_text(contracts[fn.contract_name]))
        lines.append("```")
        lines.append("")
    return lines


def generate_doc(source: str, filename: str) -> str:
    """Render one .lat source as Markdown documentation."""
    program = parse_source(source, filename)
    module = Path(filename).stem
    contracts = {}
    structs = []
    enums = []
    fns = []
    impls = []
    for item in program.items:
        kind = type(item).__name__
        if kind == "Contract":
            contracts[item.name] = item
        elif kind == "StructDef":
            structs.append(item)
        elif kind == "EnumDef":
            enums.append(item)
        elif kind == "FnDef":
            fns.append(item)
        elif kind == "ImplDef":
            impls.append(item)
    lines = [f"# {module}", "",
             "Generated by `lat doc` (Lattice, SLRB Labs).", ""]
    if contracts:
        lines.append("## Contracts")
        lines.append("")
        for contract in contracts.values():
            lines.append(f"### `{contract.name}`")
            lines.append("")
            lines.append("```lat")
            lines.append(f"contract {contract.name} {{")
            for part in _contract_text(contract).split("\n"):
                if part:
                    lines.append(f"    {part}")
            lines.append("}")
            lines.append("```")
            lines.append("")
    if fns:
        lines.append("## Functions")
        lines.append("")
        for fn in fns:
            lines.extend(_fn_doc(fn, contracts))
    for impl in impls:
        of = f" of `{impl.contract_name}`" if impl.contract_name else ""
        lines.append(f"## Provider `{impl.name}`{of}")
        lines.append("")
        for method in impl.methods:
            lines.extend(_fn_doc(method, contracts))
    if structs:
        lines.append("## Structs")
        lines.append("")
        for struct in structs:
            fields = ", ".join(f"{n}: {t}" for n, t in struct.fields)
            lines.append(f"### `{struct.name}`")
            lines.append("")
            lines.append("```lat")
            lines.append(f"struct {struct.name} {{ {fields} }}" if fields
                         else f"struct {struct.name} {{}}")
            lines.append("```")
            lines.append("")
    if enums:
        lines.append("## Enums")
        lines.append("")
        for enum in enums:
            parts = []
            for name, types in enum.variants:
                if types:
                    parts.append(f"{name}({', '.join(types)})")
                else:
                    parts.append(name)
            lines.append(f"### `{enum.name}`")
            lines.append("")
            lines.append("```lat")
            lines.append(f"enum {enum.name} {{ {', '.join(parts)} }}" if parts
                         else f"enum {enum.name} {{}}")
            lines.append("```")
            lines.append("")
    return "\n".join(lines)


def cmd_doc(args) -> int:
    out_dir = Path(args.output) if args.output else None
    failed = False
    for raw in args.files:
        path = Path(raw)
        if not path.exists():
            print(f"lat: file not found: {path}", file=sys.stderr)
            failed = True
            continue
        try:
            source = path.read_text(encoding="utf-8")
            text = generate_doc(source, str(path))
        except LatticeError as err:
            print(err.to_diagnostic().render_text(), file=sys.stderr)
            failed = True
            continue
        dest_dir = out_dir if out_dir is not None else path.parent
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / (path.stem + ".md")
        dest.write_text(text, encoding="utf-8")
        print(f"wrote {dest}")
    return 1 if failed else 0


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

    p = sub.add_parser("test", help="run Lattice tests")
    p.add_argument("target", nargs="?", default=None,
                   help="test file or directory (default: tests/ if it "
                        "has .lat files, else the current directory)")
    p.set_defaults(func=cmd_test)

    p = sub.add_parser("fmt", help="format Lattice source files")
    p.add_argument("files", nargs="+")
    p.add_argument("--check", action="store_true",
                   help="report files that would change, do not write")
    p.set_defaults(func=cmd_fmt)

    p = sub.add_parser("doc", help="generate Markdown docs from .lat files")
    p.add_argument("files", nargs="+")
    p.add_argument("-o", "--output", default=None,
                   help="output directory (default: alongside each input)")
    p.set_defaults(func=cmd_doc)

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
