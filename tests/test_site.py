"""Site checks (Phase 4): the try-it editor's embedded snippets must
match the real example files, app.js must parse, and index.html must
be well-formed."""

import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ["sha256", "json-roundtrip", "http-framing", "cli-tool"]


def test_app_js_parses():
    res = subprocess.run(["node", "--check", str(ROOT / "site" / "app.js")],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_index_html_well_formed():
    class Checker(HTMLParser):
        VOID = {"meta", "link", "br", "img", "input", "hr"}

        def __init__(self):
            super().__init__()
            self.stack = []

        def handle_starttag(self, tag, attrs):
            if tag not in self.VOID:
                self.stack.append(tag)

        def handle_endtag(self, tag):
            assert self.stack, f"closing {tag} with empty stack"
            assert self.stack[-1] == tag, \
                f"closing {tag}, expected {self.stack[-1]}"
            self.stack.pop()

    parser = Checker()
    parser.feed((ROOT / "site" / "index.html").read_text())
    assert parser.stack == []


def test_example_select_present():
    html = (ROOT / "site" / "index.html").read_text()
    assert 'id="example-select"' in html
    for name in EXAMPLES:
        assert f'value="{name}"' in html


@pytest.mark.parametrize("name", EXAMPLES)
def test_embedded_snippet_matches_real_example(name):
    app_js = (ROOT / "site" / "app.js").read_text()
    assert "kept in sync by hand" in app_js
    match = re.search(r"var EXAMPLES = (\{[\s\S]*?\n  \});", app_js)
    assert match, "EXAMPLES block not found in app.js"
    snippets = json.loads(match.group(1))
    real = (ROOT / "examples" / name / "main.lat").read_text().rstrip("\n")
    assert snippets[name] == real, \
        f"site/app.js snippet for {name} drifted from examples/{name}/main.lat"
