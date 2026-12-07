"""CLI end-to-end tests via subprocess with the venv python."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_PY = ROOT / ".venv" / "bin" / "python"
SRC = ROOT / "src"


def run_cli(*args, cwd=None):
    env = {"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        [str(VENV_PY), "-m", "lattice", *args],
        capture_output=True, text=True, cwd=str(cwd or ROOT), env=env,
    )


def test_version():
    res = run_cli("--version")
    assert res.returncode == 0
    assert res.stdout.strip() == "Lattice 0.1.0 — by SLRB Labs"


def test_check_hello_world():
    res = run_cli("check", "examples/hello-world/main.lat")
    assert res.returncode == 0
    assert "ok" in res.stdout


def test_run_hello_world():
    res = run_cli("run", "examples/hello-world/main.lat")
    assert res.returncode == 0
    assert res.stdout.strip() == "Hello, Lattice!"


def test_check_syntax_error_reports_line_col(tmp_path):
    bad = tmp_path / "bad.lat"
    bad.write_text("fn f() {\n  let x = \n}\n")
    res = run_cli("check", str(bad))
    assert res.returncode == 1
    assert "bad.lat:3:" in res.stdout
    assert "E1005" in res.stdout


def test_check_json_format(tmp_path):
    bad = tmp_path / "bad.lat"
    bad.write_text("fn f() {\n  let x = \n}\n")
    res = run_cli("check", "--format", "json", str(bad))
    assert res.returncode == 1
    data = json.loads(res.stdout)
    assert data["ok"] is False
    assert data["diagnostics"][0]["code"] == "E1005"


def test_fmt_end_to_end_idempotent(tmp_path):
    messy = tmp_path / "messy.lat"
    messy.write_text('fn   main( ) effects{io}{print( "Hello, Lattice!" )}\n')
    res = run_cli("fmt", str(messy))
    assert res.returncode == 0
    once = messy.read_text()
    res2 = run_cli("fmt", str(messy))
    assert res2.returncode == 0
    assert messy.read_text() == once
    assert once == 'fn main() effects { io } {\n    print("Hello, Lattice!")\n}\n'


def test_init_scaffolds(tmp_path):
    res = run_cli("init", "my-app", cwd=tmp_path)
    assert res.returncode == 0
    assert (tmp_path / "my-app" / "lattice.toml").exists()
    assert (tmp_path / "my-app" / "src" / "main.lat").exists()
    res2 = run_cli("run", str(tmp_path / "my-app" / "src" / "main.lat"))
    assert res2.returncode == 0
    assert res2.stdout.strip() == "Hello, Lattice!"


def test_build_hello_world_runnable(tmp_path):
    out = tmp_path / "hello.py"
    res = run_cli("build", "examples/hello-world/main.lat", "-o", str(out))
    assert res.returncode == 0
    assert out.exists()
    run = subprocess.run([str(VENV_PY), str(out)], capture_output=True, text=True)
    assert run.returncode == 0
    assert run.stdout.strip() == "Hello, Lattice!"


def test_test_and_doc_are_implemented(tmp_path):
    # Phase 4: `test` and `doc` are no longer stubs.
    res = run_cli("test", "tests/fixtures/sample_test.lat")
    assert res.returncode == 0
    assert "PASS test_sha256_hello" in res.stdout
    src = tmp_path / "hello.lat"
    src.write_text('fn main() effects { io } {\n    print("Hello, Lattice!")\n}\n')
    res2 = run_cli("doc", str(src), "-o", str(tmp_path / "docs"))
    assert res2.returncode == 0
    assert (tmp_path / "docs" / "hello.md").exists()


def test_proof_update_check_inspect(tmp_path):
    src = tmp_path / "c.lat"
    src.write_text(
        "contract Sorted {\n  requires len(xs) >= 0\n  ensures len(result) == len(xs)\n}\n"
        "fn sort(xs: List[Int]) -> List[Int] contract Sorted { return xs }\n")
    res = run_cli("proof", "update", str(src))
    assert res.returncode == 0
    proof_path = tmp_path / "c.lat.latproof"
    assert proof_path.exists()
    proof = json.loads(proof_path.read_text())
    assert proof["format"] == "lattice-proof/1"
    assert proof["contracts"][0]["name"] == "Sorted"
    res2 = run_cli("proof", "check", str(src))
    assert res2.returncode == 0
    res3 = run_cli("proof", "inspect", str(src))
    assert res3.returncode == 0
    assert "Sorted" in res3.stdout
