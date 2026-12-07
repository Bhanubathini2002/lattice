"""`lat test` end-to-end tests via subprocess (Phase 4)."""

import subprocess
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


def test_lat_test_passing_file():
    res = run_cli("test", "tests/fixtures/sample_test.lat")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "PASS test_sha256_hello" in res.stdout
    assert "PASS test_crc32_empty" in res.stdout
    assert "4 passed, 0 failed, 4 test(s) in 1 file(s)" in res.stdout


def test_lat_test_failing_file():
    res = run_cli("test", "tests/fixtures/failing.lat")
    assert res.returncode == 1
    assert "PASS test_passes" in res.stdout
    assert "FAIL test_fails: assertion failed: one is not two" in res.stdout
    assert "1 passed, 1 failed, 2 test(s) in 1 file(s)" in res.stdout


def test_lat_test_dir_discovery(tmp_path):
    good = tmp_path / "ok_test.lat"
    good.write_text(
        'fn test_math() {\n    assert(2 + 2 == 4, "two plus two")\n}\n')
    plain = tmp_path / "plain.lat"
    plain.write_text('fn helper() -> Int {\n    return 1\n}\n')
    res = run_cli("test", str(tmp_path))
    assert res.returncode == 0, res.stdout + res.stderr
    assert "PASS test_math" in res.stdout
    assert "1 test(s) in 2 file(s)" in res.stdout


def test_lat_test_default_discovers_fixtures():
    # Default target is tests/; the failing fixture is named failing.lat
    # (not *_test.lat) so it is NOT discovered by default.
    res = run_cli("test")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "PASS test_sha256_hello" in res.stdout
    assert "FAIL" not in res.stdout


def test_lat_test_missing_target():
    res = run_cli("test", "no-such-dir")
    assert res.returncode == 2
    assert "no such file or directory" in res.stderr


def test_lat_test_parse_error(tmp_path):
    bad = tmp_path / "bad_test.lat"
    bad.write_text("fn test_broken() {\n  let x = \n}\n")
    res = run_cli("test", str(bad))
    assert res.returncode == 1
    assert "FAIL" in res.stdout


def test_lat_test_no_test_functions(tmp_path):
    empty = tmp_path / "empty_test.lat"
    empty.write_text('fn main() effects { io } {\n    print("hi")\n}\n')
    res = run_cli("test", str(empty))
    assert res.returncode == 1
    assert "no test functions found" in res.stderr
