"""Proof certificates for Lattice (SPEC §9). Original work by SLRB Labs.

``.latproof`` JSON format ``lattice-proof/1`` (kept byte-compatible with
the Phase 1 files: same keys, same canonical-hash computation):

    {"format": "lattice-proof/1", "source": "<name>",
     "source_sha256": "...",
     "contracts": [{"name": ..., "status": "proved|failed|unknown|unsafe-skipped",
                    "method": "z3|fallback|none", "unsafe_count": 0,
                    "checked_at": "<ISO UTC>",
                    "counterexample": {...}   # only when status == failed
                   }],
     "prev_hash": "<sha256 of previous proof file or 0*64>",
     "hash": "<sha256 over canonical JSON without the hash field>"}

- ``update``: verify every contract (real verifier), write the file.
- ``check``: recompute the source hash, verify the stored hash over the
  stored body (tamper detection), re-verify every contract and require
  the re-verified status/method/unsafe_count to match the stored entry;
  exit non-zero on any mismatch or any failed contract. ``unsafe-skipped``
  only warns. Note the stored ``checked_at`` timestamps are not compared:
  re-verification necessarily runs at a different time.
- ``inspect``: print a human summary.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .lexer import LatticeError
from .parser import parse_source
from .verifier import verify_program

ZERO_HASH = "0" * 64


def proof_path_for(source_path: Path) -> Path:
    return source_path.with_suffix(source_path.suffix + ".latproof")


def canonical_hash(body_without_hash: dict) -> str:
    canonical = json.dumps(body_without_hash, sort_keys=True,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def build_proof(source_path: Path, use_z3: bool = True) -> dict:
    """Verify the source and build the proof dict (not yet written)."""
    source = source_path.read_text(encoding="utf-8")
    program = parse_source(source, str(source_path))
    results = verify_program(program, str(source_path), use_z3=use_z3)
    checked_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    body = {
        "format": "lattice-proof/1",
        "source": source_path.name,
        "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "contracts": [r.to_proof_entry(checked_at) for r in results],
        "prev_hash": _prev_hash(source_path),
    }
    body["hash"] = canonical_hash(body)
    return body


def _prev_hash(source_path: Path) -> str:
    proof_path = proof_path_for(source_path)
    if proof_path.exists():
        try:
            return json.loads(proof_path.read_text())["hash"]
        except (ValueError, KeyError, OSError):
            return ZERO_HASH
    return ZERO_HASH


def update_proof(source_path: Path, use_z3: bool = True) -> tuple[dict, Path]:
    """Verify + write the proof file. Returns (proof dict, proof path)."""
    proof = build_proof(source_path, use_z3=use_z3)
    proof_path = proof_path_for(source_path)
    proof_path.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    return proof, proof_path


def check_proof(source_path: Path, use_z3: bool = True) -> list[str]:
    """Re-verify a proof file. Returns a list of error strings (empty = ok).

    Warnings (unsafe-skipped contracts) are returned as strings prefixed
    with "warning: " and do not count as errors.
    """
    proof_path = proof_path_for(source_path)
    problems: list[str] = []
    if not source_path.exists():
        return [f"file not found: {source_path}"]
    if not proof_path.exists():
        return [f"no proof file for {source_path} (run 'lat proof update' first)"]
    try:
        proof = json.loads(proof_path.read_text())
    except ValueError as exc:
        return [f"{proof_path}: invalid JSON: {exc}"]
    if proof.get("format") != "lattice-proof/1":
        problems.append(f"{proof_path}: unknown proof format "
                        f"{proof.get('format')!r}")
    source = source_path.read_text(encoding="utf-8")
    sha = hashlib.sha256(source.encode()).hexdigest()
    if proof.get("source_sha256") != sha:
        problems.append(f"{source_path}: source hash mismatch "
                        f"(source changed since proof)")
    body = {k: v for k, v in proof.items() if k != "hash"}
    if canonical_hash(body) != proof.get("hash"):
        problems.append(f"{source_path}: proof hash mismatch "
                        f"(proof file was tampered with)")
    if problems:
        return problems
    try:
        program = parse_source(source, str(source_path))
    except LatticeError as err:
        return [f"{source_path}: {err}"]
    fresh = verify_program(program, str(source_path), use_z3=use_z3)
    stored = {c.get("name"): c for c in proof.get("contracts", [])}
    for result in fresh:
        entry = stored.get(result.name)
        if entry is None:
            problems.append(f"{source_path}: contract '{result.name}' "
                            f"is missing from the proof file")
            continue
        if entry.get("status") != result.status:
            problems.append(
                f"{source_path}: contract '{result.name}' status mismatch: "
                f"proof says {entry.get('status')!r}, "
                f"re-verification says {result.status!r}")
        elif entry.get("method") != result.method:
            problems.append(
                f"{source_path}: contract '{result.name}' method mismatch: "
                f"proof says {entry.get('method')!r}, "
                f"re-verification says {result.method!r}")
        elif entry.get("unsafe_count") != result.unsafe_count:
            problems.append(
                f"{source_path}: contract '{result.name}' unsafe_count "
                f"mismatch: proof says {entry.get('unsafe_count')!r}, "
                f"re-verification says {result.unsafe_count!r}")
        if result.status == "failed":
            problems.append(f"{source_path}: failed contract '{result.name}'")
        elif result.status == "unsafe-skipped":
            problems.append(f"warning: {source_path}: contract "
                            f"'{result.name}' is unsafe-skipped "
                            f"({result.unsafe_count} unsafe block(s))")
    for name in stored:
        if name not in {r.name for r in fresh}:
            problems.append(f"{source_path}: proof lists contract {name!r} "
                            f"which no longer exists in the source")
    return problems


def inspect_proof(source_path: Path) -> str:
    """Human-readable summary of a proof file (raises on missing/bad file)."""
    proof_path = proof_path_for(source_path)
    proof = json.loads(proof_path.read_text())
    lines = [
        f"{source_path}:",
        f"  format: {proof.get('format')}",
        f"  source_sha256: {proof.get('source_sha256')}",
        f"  prev_hash: {proof.get('prev_hash')}",
        f"  hash: {proof.get('hash')}",
    ]
    for contract in proof.get("contracts", []):
        line = (f"  contract {contract['name']}: {contract['status']} "
                f"(method={contract['method']}, "
                f"unsafe_count={contract['unsafe_count']})")
        if contract.get("counterexample") is not None:
            pairs = ", ".join(f"{k}={v}"
                              for k, v in contract["counterexample"].items())
            line += f" [counterexample: {pairs}]"
        lines.append(line)
    if not proof.get("contracts"):
        lines.append("  (no contracts)")
    return "\n".join(lines)
