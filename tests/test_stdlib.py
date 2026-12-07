"""Phase 4 stdlib tests: Python registry unit tests, in-process
interpreter tests of every stdlib .lat module, and subprocess
check/proof/run assertions for every stdlib file and example."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VENV_PY = ROOT / ".venv" / "bin" / "python"
SRC = ROOT / "src"

sys.path.insert(0, str(SRC))

from lattice.interpreter import Interpreter  # noqa: E402
from lattice.parser import parse_source  # noqa: E402
from lattice.stdlib_py import (  # noqa: E402
    crc32,
    json_decode,
    json_encode,
    map_contains,
    map_get,
    map_set,
    sha256_hex,
    sort_ints,
    sort_strs,
)

STDLIB_MODULES = ["map", "sort", "sha256", "json", "http", "crc32",
                  "bytebuffer", "slice", "str"]
EXAMPLES = {
    "sha256": "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
    "json-roundtrip": "[1, 2, 3]",
    "http-framing": "GET /hello HTTP/1.1",
    "cli-tool": "lines: 2\nwords: 5\nchars: 32",
}


def run_cli(*args, cwd=None):
    env = {"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        [str(VENV_PY), "-m", "lattice", *args],
        capture_output=True, text=True, cwd=str(cwd or ROOT), env=env,
    )


def load_stdlib(name: str) -> Interpreter:
    path = ROOT / "stdlib" / f"{name}.lat"
    program = parse_source(path.read_text(encoding="utf-8"), str(path))
    return Interpreter(program, str(path))


def call(interp: Interpreter, name: str, *args):
    return interp.call_fn(interp.functions[name], list(args))


# ---------------------------------------------------------------------------
# Python stdlib_py registry (the interpreter's std::* implementations)
# ---------------------------------------------------------------------------

def test_registry_sha256_vectors():
    assert sha256_hex("hello") == \
        "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert sha256_hex("") == \
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_registry_crc32_vectors():
    assert crc32("") == 0
    assert crc32("hello") == 0x3610A686
    assert crc32("123456789") == 0xCBF43926


def test_registry_json_roundtrip():
    assert json_decode(json_encode([1, 2, 3])) == [1, 2, 3]
    assert json_decode(json_encode({"a": 1})) == {"a": 1}
    assert json_decode('"hi"') == "hi"


def test_registry_map_ops():
    m = {"a": 1}
    assert map_get(m, "a") == ("Some", 1)
    assert map_get(m, "zzz") is None
    assert map_contains(m, "a") is True
    assert map_contains(m, "zzz") is False
    map_set(m, "b", 2)
    assert m["b"] == 2


def test_registry_sorts():
    assert sort_ints([3, 1, 2]) == [1, 2, 3]
    assert sort_ints([]) == []
    assert sort_strs(["b", "a"]) == ["a", "b"]


# ---------------------------------------------------------------------------
# .lat stdlib functions, run in-process through the interpreter
# ---------------------------------------------------------------------------

def test_lat_sort():
    interp = load_stdlib("sort")
    assert call(interp, "sort", [5, 2, 9, 1, 7]) == [1, 2, 5, 7, 9]
    assert call(interp, "sort", []) == []
    assert call(interp, "sorted_ints", [3, 1, 2]) == [1, 2, 3]
    assert call(interp, "sorted_strs", ["b", "a"]) == ["a", "b"]


def test_lat_map():
    interp = load_stdlib("map")
    m = {"a": 1, "b": 2}
    assert call(interp, "size", dict(m)) == 2
    assert call(interp, "contains_key", dict(m), "a") is True
    assert call(interp, "contains_key", dict(m), "z") is False
    assert call(interp, "get_opt", dict(m), "b") == ("Some", 2)
    assert call(interp, "get_opt", dict(m), "z") is None
    assert call(interp, "get_or", dict(m), "z", 7) == 7
    assert call(interp, "get_or", dict(m), "a", 7) == 1
    assert call(interp, "keys_of", dict(m)) == ["a", "b"]
    assert sorted(call(interp, "values_of", dict(m))) == [1, 2]


def test_lat_sha256():
    interp = load_stdlib("sha256")
    assert call(interp, "hex", "hello") == sha256_hex("hello")
    assert len(call(interp, "hex", "hello")) == 64
    assert call(interp, "is_hex64", sha256_hex("hello")) is True
    assert call(interp, "is_hex64", "xyz") is False
    assert call(interp, "is_hex64", "g" * 64) is False


def test_lat_crc32():
    interp = load_stdlib("crc32")
    assert call(interp, "crc32_of", "hello") == 0x3610A686
    assert call(interp, "crc32_of", "") == 0
    assert call(interp, "crc32_as_int", "hello") == 0x3610A686


def test_lat_json():
    interp = load_stdlib("json")
    assert call(interp, "encode_ints", [1, 2, 3]) == "[1, 2, 3]"
    assert call(interp, "encode_str", "hi") == '"hi"'
    assert call(interp, "decode_text", "[1, 2, 3]") == "[1, 2, 3]"
    assert call(interp, "roundtrip_ints", [1, 2, 3]) is True
    assert call(interp, "roundtrip_ints", []) is True


def test_lat_str():
    interp = load_stdlib("str")
    assert call(interp, "split", "a,b,c", ",") == ["a", "b", "c"]
    assert call(interp, "split", "abc", ",") == ["abc"]
    assert call(interp, "split", "", ",") == [""]
    assert call(interp, "join", ["a", "b", "c"], "-") == "a-b-c"
    assert call(interp, "join", [], "-") == ""
    assert call(interp, "contains_str", "hello", "ell") is True
    assert call(interp, "contains_str", "hello", "z") is False
    assert call(interp, "contains_str", "hello", "") is True
    assert call(interp, "starts_with", "hello", "he") is True
    assert call(interp, "starts_with", "hello", "lo") is False
    assert call(interp, "trim", "  hi  ") == "hi"
    assert call(interp, "trim", "hi") == "hi"
    assert call(interp, "to_upper", "hello") == "HELLO"
    assert call(interp, "to_upper", "a1b") == "A1B"


def test_lat_bytebuffer():
    interp = load_stdlib("bytebuffer")
    buf = call(interp, "new_buf", 3)
    assert call(interp, "buf_len", buf) == 3
    assert call(interp, "read_u8", buf, 0) == ("Ok", 0)
    assert call(interp, "read_u8", buf, 5) == ("Err", "out of bounds")
    assert call(interp, "read_u8", buf, -1) == ("Err", "out of bounds")
    ok = call(interp, "write_u8", buf, 1, 42)
    assert ok[0] == "Ok"
    assert call(interp, "read_u8", ok[1], 1) == ("Ok", 42)
    assert call(interp, "write_u8", buf, 9, 1)[0] == "Err"


def test_lat_slice():
    interp = load_stdlib("slice")
    view = call(interp, "make", [10, 20, 30, 40], 1, 3)
    assert view[0] == "Ok"
    assert call(interp, "slice_len", view[1]) == 2
    assert call(interp, "get", view[1], 0) == ("Some", 20)
    assert call(interp, "get", view[1], 1) == ("Some", 30)
    assert call(interp, "get", view[1], 2) is None
    assert call(interp, "get", view[1], -1) is None
    assert call(interp, "to_list", view[1]) == [20, 30]
    assert call(interp, "make", [1, 2], 0, 5)[0] == "Err"
    assert call(interp, "make", [1, 2], 2, 1)[0] == "Err"


def test_lat_http():
    interp = load_stdlib("http")
    raw = "GET /hello HTTP/1.1\nHost: example.com\n\nbody here"
    req = call(interp, "parse_request", raw)
    assert req["method"] == "GET"
    assert req["path"] == "/hello"
    assert req["version"] == "HTTP/1.1"
    assert req["host"] == "example.com"
    assert req["body"] == "body here"
    resp = call(interp, "build_response", 200, "OK", "hello")
    assert resp == "HTTP/1.1 200 OK\nContent-Length: 5\n\nhello"
    assert call(interp, "status_reason", 200) == "OK"
    assert call(interp, "status_reason", 404) == "Not Found"
    assert call(interp, "status_reason", 500) == "Internal Server Error"
    parsed = call(interp, "parse_response", resp)
    assert parsed["status"] == 200
    assert parsed["reason"] == "OK"
    assert parsed["body"] == "hello"


# ---------------------------------------------------------------------------
# subprocess: every stdlib file checks + its proof re-verifies
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("module", STDLIB_MODULES)
def test_stdlib_file_checks(module):
    res = run_cli("check", f"stdlib/{module}.lat")
    assert res.returncode == 0, res.stdout
    assert "ok" in res.stdout


@pytest.mark.parametrize("module", STDLIB_MODULES)
def test_stdlib_file_proof_checks(module):
    proof = ROOT / "stdlib" / f"{module}.lat.latproof"
    assert proof.exists(), f"missing proof file for stdlib/{module}"
    res = run_cli("proof", "check", f"stdlib/{module}.lat")
    assert res.returncode == 0, res.stdout + res.stderr
    data = json.loads(proof.read_text())
    assert data["contracts"], f"{module} has no contracts in its proof"
    for entry in data["contracts"]:
        assert entry["status"] in ("proved", "unknown"), entry


# ---------------------------------------------------------------------------
# subprocess: every example checks, proves, and runs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("example,expected", list(EXAMPLES.items()))
def test_example_end_to_end(example, expected):
    path = f"examples/{example}/main.lat"
    assert run_cli("check", path).returncode == 0
    assert run_cli("proof", "check", path).returncode == 0
    run = run_cli("run", path)
    assert run.returncode == 0, run.stderr
    assert expected in run.stdout
