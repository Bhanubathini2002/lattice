#!/usr/bin/env python3
"""Extract every ```lat fenced code block from the Lattice docs and run
each through `lat check`.

Usage: python3 scripts/check_docs.py
Exit 0 when every block checks clean, 1 otherwise (prints the failing
block's file, index, and diagnostics).

Checked files: docs/language-guide.md, docs/agent-guide.md,
docs/stdlib.md, README.md, skills/lattice-package-author/SKILL.md.
Blocks fenced as anything other than exactly ```lat (e.g. ```text for
signature-only illustrations) are skipped.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [
    ROOT / "docs" / "language-guide.md",
    ROOT / "docs" / "agent-guide.md",
    ROOT / "docs" / "stdlib.md",
    ROOT / "README.md",
    ROOT / "skills" / "lattice-package-author" / "SKILL.md",
]

FENCE_RE = re.compile(r"^```lat\s*$", re.MULTILINE)
END_RE = re.compile(r"^```\s*$", re.MULTILINE)


def extract_blocks(path: Path) -> list[tuple[int, str]]:
    """Return (1-based block index, source) for each ```lat block."""
    text = path.read_text(encoding="utf-8")
    blocks = []
    pos = 0
    while True:
        start = FENCE_RE.search(text, pos)
        if start is None:
            break
        end = END_RE.search(text, start.end())
        if end is None:
            blocks.append((len(blocks) + 1, text[start.end():]))
            break
        blocks.append((len(blocks) + 1, text[start.end():end.start()]))
        pos = end.end()
    return blocks


def check_block(source: str) -> tuple[bool, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    with tempfile.NamedTemporaryFile(
            "w", suffix=".lat", delete=False, encoding="utf-8") as tmp:
        tmp.write(source)
        tmp_path = tmp.name
    try:
        res = subprocess.run(
            [sys.executable, "-m", "lattice", "check", tmp_path],
            capture_output=True, text=True, cwd=str(ROOT), env=env)
        return res.returncode == 0, res.stdout + res.stderr
    finally:
        os.unlink(tmp_path)


def main() -> int:
    total = 0
    failed: list[tuple[Path, int, str, str]] = []
    for doc in DOCS:
        for index, source in extract_blocks(doc):
            total += 1
            ok, output = check_block(source)
            first = next((ln for ln in source.splitlines() if ln.strip()),
                         "<empty>")
            if ok:
                print(f"PASS {doc.relative_to(ROOT)} block {index}: {first[:60]}")
            else:
                print(f"FAIL {doc.relative_to(ROOT)} block {index}: {first[:60]}")
                failed.append((doc, index, source, output))
    print(f"\n{total - len(failed)}/{total} doc blocks pass `lat check`")
    for doc, index, _source, output in failed:
        print(f"\n--- FAIL {doc.relative_to(ROOT)} block {index} ---")
        print(output.rstrip())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
