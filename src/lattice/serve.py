"""Playground API server for Lattice (SPEC §16). Original work by SLRB Labs.

Stdlib-only ``http.server``, bound to 127.0.0.1 (default port 18770).
Endpoints:

- ``GET /health`` -> ``{"ok": true, "version": ..., "z3": bool}``
- ``POST /api/check {"source": "..."}`` -> diagnostics JSON
  (``{"diagnostics": [...], "ok": bool}``) via the real pipeline.
- ``POST /api/run {"source": "..."}`` -> ``{"ok": bool, "stdout": str,
  "diagnostics": [...]}`` by running the interpreter in-process with
  stdout captured and a hard 5 s timeout (the worker runs in a daemon
  thread; on timeout the thread is abandoned and a timeout error is
  reported -- the interpreter has no cancellation point).

Limits: 64 KiB source cap (413 with a JSON error above it). Serves
nothing else: no static files (Caddy serves the site).

No filesystem/network access from run code: the Lattice interpreter has
no file or network builtins at all -- ``print``/``len``/``str``/``push``/
``pop``/``contains``/``sha256``/casts/``assert`` are the only builtins,
and any ``std::`` call raises a runtime error ("unknown stdlib function";
see the test in ``tests/test_serve.py``). This module adds no new
capability to run code.
"""

from __future__ import annotations

import contextlib
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from .diagnostics import Diagnostic
from .interpreter import Interpreter, RuntimeError_
from .lexer import LatticeError
from .parser import parse_source
from .pipeline import check_source
from .verifier import HAS_Z3

MAX_SOURCE_BYTES = 64 * 1024
RUN_TIMEOUT_SECONDS = 5.0


def _run_source(source: str, filename: str = "<playground>") -> dict:
    """Parse + run source in-process, capturing stdout.

    Returns {"ok", "stdout", "diagnostics"}. Runs on the caller's thread;
    the caller is responsible for the timeout.
    """
    diagnostics: list[Diagnostic] = []
    stdout = io.StringIO()
    try:
        program = parse_source(source, filename)
    except LatticeError as err:
        diagnostics.append(err.to_diagnostic())
        return {"ok": False, "stdout": "", "diagnostics": diagnostics}
    interp = Interpreter(program, filename)
    try:
        with contextlib.redirect_stdout(stdout):
            interp.run_main([])
    except RuntimeError_ as err:
        span = err.span
        diagnostics.append(Diagnostic(
            file=filename, line=span.line if span else 1,
            col=span.col if span else 1, code="E9001",
            severity="error", message=err.message))
        return {"ok": False, "stdout": stdout.getvalue(),
                "diagnostics": diagnostics}
    return {"ok": True, "stdout": stdout.getvalue(), "diagnostics": []}


def _run_source_with_timeout(source: str) -> dict:
    """Run source with a hard timeout; on timeout abandon the worker."""
    result: dict = {}

    def worker():
        result.update(_run_source(source))

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(timeout=RUN_TIMEOUT_SECONDS)
    if thread.is_alive():
        return {
            "ok": False,
            "stdout": "",
            "diagnostics": [Diagnostic(
                file="<playground>", line=1, col=1, code="E9002",
                severity="error",
                message=f"run timed out after {RUN_TIMEOUT_SECONDS:g}s")],
        }
    return result


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # -- plumbing ------------------------------------------------------
    def log_message(self, *args):  # keep test output quiet
        pass

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self):
        """Return (payload, error_status, error_payload)."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None, 400, {"error": "invalid Content-Length"}
        if length > MAX_SOURCE_BYTES:
            return None, 413, {"error": "source exceeds 64 KiB cap"}
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            return json.loads(raw or b"{}"), None, None
        except ValueError:
            return None, 400, {"error": "invalid JSON body"}

    def _source_from(self, payload):
        if not isinstance(payload, dict) or not isinstance(payload.get("source"), str):
            return None, 400, {"error": "expected JSON {\"source\": \"...\"}"}
        source = payload["source"]
        if len(source.encode()) > MAX_SOURCE_BYTES:
            return None, 413, {"error": "source exceeds 64 KiB cap"}
        return source, None, None

    # -- routes --------------------------------------------------------
    # Paths accept an optional "/api" prefix: behind Caddy the public
    # URLs are /api/health, /api/check, /api/run (proxy keeps the prefix),
    # while direct local use is /health, /api/check, /api/run.
    def _route(self) -> str:
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/"):
            return path[4:]
        return path

    def do_GET(self):
        if self._route() == "/health":
            self._send_json(200, {"ok": True, "version": __version__,
                                  "z3": HAS_Z3})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        if self._route() == "/check":
            payload, status, error = self._read_json_body()
            if error is not None:
                self._send_json(status, error)
                return
            source, status, error = self._source_from(payload)
            if error is not None:
                self._send_json(status, error)
                return
            diagnostics = check_source(source, "<playground>")
            ok = not any(d.severity == "error" for d in diagnostics)
            self._send_json(200, {"diagnostics": [d.to_dict() for d in diagnostics],
                                  "ok": ok})
            return
        if self._route() == "/run":
            payload, status, error = self._read_json_body()
            if error is not None:
                self._send_json(status, error)
                return
            source, status, error = self._source_from(payload)
            if error is not None:
                self._send_json(status, error)
                return
            result = _run_source_with_timeout(source)
            self._send_json(200, {
                "ok": result["ok"],
                "stdout": result["stdout"],
                "diagnostics": [d.to_dict() if isinstance(d, Diagnostic) else d
                                for d in result["diagnostics"]],
            })
            return
        self._send_json(404, {"error": "not found"})


def create_server(port: int = 18770) -> ThreadingHTTPServer:
    """Create (but do not start) the playground server on 127.0.0.1."""
    return ThreadingHTTPServer(("127.0.0.1", port), _Handler)


def serve(port: int = 18770) -> None:
    """Block serving the playground API on 127.0.0.1:port."""
    server = create_server(port)
    print(f"Lattice playground listening on 127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:  # pragma: no cover - manual stop
        pass
    finally:
        server.server_close()
