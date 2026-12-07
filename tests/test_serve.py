"""Playground API tests (SPEC §16): real HTTP against an ephemeral port."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from lattice.serve import MAX_SOURCE_BYTES, create_server

HELLO = 'fn main() effects { io } { print("Hello, Lattice!") }\n'

BAD_SYNTAX = "fn f() {\n  let x = \n}\n"

RUNTIME_ERROR = 'fn main() effects { io } { nosuchfn(1) }\n'

STD_CALL = 'fn main() effects { io } { std::http::get("http://example.com") }\n'

INFINITE_LOOP = "fn main() effects { io } { while true { } }\n"


@pytest.fixture(scope="module")
def server():
    srv = create_server(0)  # ephemeral port
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def base_url(server):
    port = server.server_address[1]
    return f"http://127.0.0.1:{port}"


def _request(base_url, method, path, payload=None, raw=None):
    data = raw if raw is not None else (
        json.dumps(payload).encode() if payload is not None else None)
    req = urllib.request.Request(base_url + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def test_health(base_url):
    status, body = _request(base_url, "GET", "/health")
    assert status == 200
    assert body["ok"] is True
    assert body["version"] == "0.1.0"
    assert isinstance(body["z3"], bool)


def test_health_api_prefix(base_url):
    # Behind Caddy the public URL is /api/health (proxy keeps the prefix).
    status, body = _request(base_url, "GET", "/api/health")
    assert status == 200
    assert body["ok"] is True


def test_check_valid_source(base_url):
    status, body = _request(base_url, "POST", "/api/check", {"source": HELLO})
    assert status == 200
    assert body["ok"] is True
    assert body["diagnostics"] == []


def test_check_syntax_error(base_url):
    status, body = _request(base_url, "POST", "/api/check", {"source": BAD_SYNTAX})
    assert status == 200
    assert body["ok"] is False
    assert any(d["code"] == "E1005" for d in body["diagnostics"])


def test_check_failed_contract(base_url):
    src = ("contract C { requires x > 0 ensures result > 0 }\n"
           "fn dec(x: Int) -> Int contract C { return x - 1 }\n")
    status, body = _request(base_url, "POST", "/api/check", {"source": src})
    assert status == 200
    # With Z3 the contract fails (E4001 error); without it, unknown warning.
    assert any(d["code"] in ("E4001", "E4002") for d in body["diagnostics"])


def test_run_hello(base_url):
    status, body = _request(base_url, "POST", "/api/run", {"source": HELLO})
    assert status == 200
    assert body["ok"] is True
    assert body["stdout"] == "Hello, Lattice!\n"
    assert body["diagnostics"] == []


def test_run_runtime_error(base_url):
    status, body = _request(base_url, "POST", "/api/run", {"source": RUNTIME_ERROR})
    assert status == 200
    assert body["ok"] is False
    assert body["diagnostics"]
    assert body["diagnostics"][0]["code"] == "E9001"


def test_run_rejects_std_calls(base_url):
    # No filesystem/network access from run code: std:: calls fail.
    status, body = _request(base_url, "POST", "/api/run", {"source": STD_CALL})
    assert status == 200
    assert body["ok"] is False
    assert "std::http::get" in body["diagnostics"][0]["message"]


def test_run_timeout(base_url):
    status, body = _request(base_url, "POST", "/api/run",
                            {"source": INFINITE_LOOP})
    assert status == 200
    assert body["ok"] is False
    assert any(d["code"] == "E9002" for d in body["diagnostics"])
    assert "timed out" in body["diagnostics"][0]["message"]


def test_source_cap_413_on_check(base_url):
    big = "x" * (MAX_SOURCE_BYTES + 1)
    status, body = _request(base_url, "POST", "/api/check", {"source": big})
    assert status == 413
    assert "64 KiB" in body["error"]


def test_source_cap_413_on_run(base_url):
    big = "x" * (MAX_SOURCE_BYTES + 1)
    status, body = _request(base_url, "POST", "/api/run", {"source": big})
    assert status == 413


def test_invalid_json_body(base_url):
    status, body = _request(base_url, "POST", "/api/check", raw=b"{not json")
    assert status == 400
    assert "error" in body


def test_missing_source_field(base_url):
    status, body = _request(base_url, "POST", "/api/check", {"nope": 1})
    assert status == 400


def test_unknown_route_404(base_url):
    status, body = _request(base_url, "GET", "/nope")
    assert status == 404
    status, body = _request(base_url, "POST", "/api/nope", {"source": HELLO})
    assert status == 404
