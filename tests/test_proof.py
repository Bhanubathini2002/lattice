"""Proof certificate tests (SPEC §9): update/check/inspect round-trips."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from lattice.proof import (
    build_proof,
    check_proof,
    inspect_proof,
    proof_path_for,
    update_proof,
)

ROOT = Path(__file__).resolve().parent.parent
VENV_PY = ROOT / ".venv" / "bin" / "python"
SRC = ROOT / "src"

GOOD = """
contract C { requires x > 0 ensures result > 0 }
fn inc(x: Int) -> Int contract C { return x + 1 }
"""

BAD = """
contract C { requires x > 0 ensures result > 0 }
fn dec(x: Int) -> Int contract C { return x - 1 }
"""

UNSAFE_SRC = """
contract C { requires x > 0 ensures result > 0 }
fn f(x: Int) -> Int contract C {
    unsafe { let y: Int = x }
    return x + 1
}
"""


def _write(tmp_path, name="main.lat", source=GOOD):
    path = tmp_path / name
    path.write_text(source)
    return path


def _run_cli(*args, cwd=None):
    env = {"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        [str(VENV_PY), "-m", "lattice", *args],
        capture_output=True, text=True, cwd=str(cwd or ROOT), env=env,
    )


def test_update_then_check_round_trip(tmp_path):
    path = _write(tmp_path)
    proof, proof_path = update_proof(path, use_z3=False)
    assert proof_path.exists()
    assert proof["format"] == "lattice-proof/1"
    assert proof["source"] == "main.lat"
    assert proof["prev_hash"] == "0" * 64
    assert len(proof["hash"]) == 64
    assert check_proof(path, use_z3=False) == []


def test_update_sets_prev_hash_to_previous_hash(tmp_path):
    path = _write(tmp_path)
    first, _ = update_proof(path, use_z3=False)
    second, _ = update_proof(path, use_z3=False)
    assert second["prev_hash"] == first["hash"]


def test_proof_check_fails_after_source_tampering(tmp_path):
    path = _write(tmp_path)
    update_proof(path, use_z3=False)
    path.write_text(path.read_text() + "\n// tampered\n")
    problems = check_proof(path, use_z3=False)
    assert any("source hash mismatch" in p for p in problems)


def test_proof_check_fails_after_proof_file_tampering(tmp_path):
    path = _write(tmp_path)
    _, proof_path = update_proof(path, use_z3=False)
    proof = json.loads(proof_path.read_text())
    proof["contracts"][0]["status"] = "failed"
    proof_path.write_text(json.dumps(proof, indent=2) + "\n")
    problems = check_proof(path, use_z3=False)
    assert any("hash mismatch" in p for p in problems)


def test_proof_check_fails_for_failed_contract(tmp_path):
    path = _write(tmp_path, source=BAD)
    update_proof(path)  # Z3 (if present) proves failure; fallback: unknown
    problems = check_proof(path)
    # With Z3 the contract is failed -> check must fail. Without Z3 the
    # stored status is unknown and re-verification agrees, so check passes;
    # assert the behaviour that must hold either way:
    stored = json.loads(proof_path_for(path).read_text())
    assert stored["contracts"][0]["status"] in ("failed", "unknown")
    from lattice.verifier import HAS_Z3
    if HAS_Z3:
        assert any("failed contract" in p for p in problems)


def test_proof_check_fails_when_status_changes(tmp_path):
    path = _write(tmp_path)
    update_proof(path, use_z3=False)
    # Rewrite the source so the contract now fails under Z3, then check
    # against the stale proof: source hash mismatch must fire first.
    path.write_text(BAD)
    problems = check_proof(path)
    assert problems


def test_inspect_prints_summary(tmp_path):
    path = _write(tmp_path)
    update_proof(path, use_z3=False)
    text = inspect_proof(path)
    assert "format: lattice-proof/1" in text
    assert "contract C:" in text
    assert "source_sha256:" in text


def test_inspect_missing_proof_raises(tmp_path):
    path = _write(tmp_path)
    with pytest.raises((OSError, ValueError)):
        inspect_proof(path)


def test_unsafe_contract_recorded_in_proof(tmp_path):
    path = _write(tmp_path, source=UNSAFE_SRC)
    proof, _ = update_proof(path, use_z3=False)
    entry = proof["contracts"][0]
    assert entry["status"] == "unsafe-skipped"
    assert entry["unsafe_count"] == 1


def test_source_sha256_matches_file(tmp_path):
    path = _write(tmp_path)
    proof, _ = update_proof(path, use_z3=False)
    expected = hashlib.sha256(path.read_text().encode()).hexdigest()
    assert proof["source_sha256"] == expected


def test_build_proof_is_hash_stable_for_same_inputs(tmp_path):
    path = _write(tmp_path)
    first = build_proof(path, use_z3=False)
    second = build_proof(path, use_z3=False)
    # checked_at differs, so hashes differ; but everything else matches.
    for key in ("format", "source", "source_sha256", "prev_hash"):
        assert first[key] == second[key]
    assert first["contracts"][0]["status"] == second["contracts"][0]["status"]


# ---------------------------------------------------------------------------
# CLI end-to-end
# ---------------------------------------------------------------------------

def test_cli_proof_update_check_inspect(tmp_path):
    path = _write(tmp_path)
    res = _run_cli("proof", "update", str(path))
    assert res.returncode == 0, res.stderr
    assert "wrote" in res.stdout
    res = _run_cli("proof", "check", str(path))
    assert res.returncode == 0, res.stderr
    assert "proof ok" in res.stdout
    res = _run_cli("proof", "inspect", str(path))
    assert res.returncode == 0, res.stderr
    assert "contract C:" in res.stdout


def test_cli_proof_check_fails_after_tamper(tmp_path):
    path = _write(tmp_path)
    assert _run_cli("proof", "update", str(path)).returncode == 0
    path.write_text(path.read_text() + "\n// tampered\n")
    res = _run_cli("proof", "check", str(path))
    assert res.returncode == 1
    assert "hash mismatch" in res.stderr


def test_cli_check_rejects_failed_contract(tmp_path):
    from lattice.verifier import HAS_Z3
    if not HAS_Z3:
        pytest.skip("needs z3 to fail this contract")
    path = _write(tmp_path, source=BAD)
    res = _run_cli("check", str(path))
    assert res.returncode == 1
    assert "E4001" in res.stdout
    assert "counterexample" in res.stdout


def test_cli_check_warns_on_unsafe_but_passes(tmp_path):
    path = _write(tmp_path, source=UNSAFE_SRC)
    res = _run_cli("check", str(path))
    assert res.returncode == 0
    assert "E4003" in res.stdout
    assert "UNSAFE" in res.stdout
