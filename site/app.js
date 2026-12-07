// Lattice playground — talks to the `lat serve` API on the same origin.
// Endpoints: POST /api/run and POST /api/check, both taking {"source": "..."}.
// Degrades gracefully with a clear message when the API is not reachable.
(function () {
  "use strict";

  var DEFAULT_SOURCE = 'fn main() effects { io } {\n  print("Hello, Lattice!")\n}';

  // Example snippets (Phase 4). These are copies of the real example
  // files under examples/<name>/main.lat, kept in sync by hand.
  // They are embedded here so the try-it editor works without
  // fetching from GitHub. Do not edit the copies without updating
  // the real example files too.
  var EXAMPLES = {
    "hello": "fn main() effects { io } {\n  print(\"Hello, Lattice!\")\n}",
    "sha256": "use std::sha256;\n\ncontract HashLen {\n    requires len(s) >= 0\n    ensures len(result) == 64\n    effects { read }\n}\n\npub fn digest(s: Str) -> Str contract HashLen {\n    return std::sha256::hex(s)\n}\n\nfn main() effects { io, read } {\n    print(digest(\"hello\"))\n}",
    "json-roundtrip": "use std::json;\n\ncontract EncodedArray {\n    requires len(xs) >= 0\n    ensures len(result) >= 2\n    effects { read }\n}\n\npub fn encode_ints(xs: List[Int]) -> Str contract EncodedArray {\n    return std::json::encode(xs)\n}\n\nfn main() effects { io, read } {\n    let xs: List[Int] = [1, 2, 3]\n    let expected: Str = str(xs)\n    let enc: Str = encode_ints(xs)\n    print(enc)\n    let dec = std::json::decode(enc)\n    assert(str(dec) == expected, \"json round-trip failed\")\n    print(str(dec))\n}",
    "http-framing": "struct Request { method: Str, path: Str, version: Str }\n\ncontract ResponseLonger {\n    requires len(body) >= 0\n    ensures len(result) >= len(body)\n}\n\nfn split_spaces(line: Str) -> List[Str] effects { alloc } {\n    let mut parts: List[Str] = []\n    let mut cur: Str = \"\"\n    for c in line {\n        if c == \" \" {\n            parts.push(cur)\n            cur = \"\"\n        } else {\n            cur = cur + c\n        }\n    }\n    parts.push(cur)\n    return parts\n}\n\nfn parse_request_line(line: Str) -> Request effects { alloc } {\n    let parts: List[Str] = split_spaces(line)\n    let mut method: Str = \"\"\n    let mut path: Str = \"\"\n    let mut version: Str = \"\"\n    if len(parts) > 0 {\n        method = parts[0]\n    }\n    if len(parts) > 1 {\n        path = parts[1]\n    }\n    if len(parts) > 2 {\n        version = parts[2]\n    }\n    let req: Request = Request { method: method, path: path, version: version }\n    return req\n}\n\nfn build_response(status: Int, reason: Str, body: Str) -> Str contract ResponseLonger {\n    return \"HTTP/1.1 \" + str(status) + \" \" + reason + \"\\nContent-Length: \" + str(len(body)) + \"\\n\\n\" + body\n}\n\nfn main() effects { io, alloc } {\n    let raw: Str = \"GET /hello HTTP/1.1\\nHost: example.com\\n\\n\"\n    let req: Request = parse_request_line(\"GET /hello HTTP/1.1\")\n    print(req.method + \" \" + req.path + \" \" + req.version)\n    let resp: Str = build_response(200, \"OK\", \"hello\")\n    print(resp)\n    print(raw)\n}",
    "cli-tool": "struct Counts { lines: Int, words: Int, chars: Int }\n\ncontract CountsNonNeg {\n    requires len(s) >= 0\n    ensures result.lines >= 0\n    effects { read }\n}\n\npub fn count(s: Str) -> Counts contract CountsNonNeg {\n    let mut lines: Int = 0\n    let mut words: Int = 0\n    let chars: Int = len(s)\n    let mut in_word: Bool = false\n    let mut last: Str = \"\"\n    for c in s {\n        last = c\n        if c == \"\\n\" {\n            lines = lines + 1\n        }\n        if c == \" \" || c == \"\\n\" || c == \"\\t\" {\n            in_word = false\n        } else if !in_word {\n            words = words + 1\n            in_word = true\n        }\n    }\n    if len(s) > 0 && last != \"\\n\" {\n        lines = lines + 1\n    }\n    let result: Counts = Counts { lines: lines, words: words, chars: chars }\n    return result\n}\n\nfn main() effects { io, read } {\n    let text: Str = \"hello lattice\\ncount these words\\n\"\n    let c: Counts = count(text)\n    print(\"lines: \" + str(c.lines))\n    print(\"words: \" + str(c.words))\n    print(\"chars: \" + str(c.chars))\n}"
  };

  var sourceEl = document.getElementById("source");
  var outputEl = document.getElementById("output");
  var statusEl = document.getElementById("api-status");
  var runBtn = document.getElementById("run-btn");
  var checkBtn = document.getElementById("check-btn");
  var resetBtn = document.getElementById("reset-btn");
  var exampleSelect = document.getElementById("example-select");

  var API_UNREACHABLE =
    "The Lattice playground API is not reachable from this page right now.\n" +
    "The site is deploying — the API (lat serve) may not be up yet.\n" +
    "You can still run this code locally:\n" +
    "  git clone https://github.com/Bhanubathini2002/lattice.git\n" +
    "  lat run your-file.lat";

  function setBusy(busy) {
    runBtn.disabled = busy;
    checkBtn.disabled = busy;
    runBtn.textContent = busy ? "Running…" : "Run";
    checkBtn.textContent = busy ? "Checking…" : "Check";
  }

  function show(text) {
    outputEl.textContent = text;
  }

  function formatDiagnostics(diagnostics) {
    if (!diagnostics || diagnostics.length === 0) {
      return "No diagnostics — clean.";
    }
    return diagnostics
      .map(function (d) {
        var where = [d.file, d.line, d.col].filter(function (x) {
          return x !== undefined && x !== null;
        }).join(":");
        var code = d.code ? "[" + d.code + "]" : "";
        var sev = d.severity || "error";
        return (where ? where + ": " : "") + sev + code + ": " + (d.message || JSON.stringify(d));
      })
      .join("\n");
  }

  function postJson(path, body) {
    return fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then(function (resp) {
      if (!resp.ok) {
        throw new Error("HTTP " + resp.status);
      }
      return resp.json();
    });
  }

  function runSource() {
    var source = sourceEl.value;
    setBusy(true);
    show("Running…");
    statusEl.textContent = "Playground API status: contacting…";
    postJson("/api/run", { source: source })
      .then(function (data) {
        statusEl.textContent = "Playground API status: reachable.";
        var parts = [];
        if (data.stdout !== undefined && data.stdout !== "") {
          parts.push("stdout:\n" + data.stdout);
        } else if (data.ok) {
          parts.push("Program ran with no output.");
        }
        if (data.diagnostics && data.diagnostics.length > 0) {
          parts.push("diagnostics:\n" + formatDiagnostics(data.diagnostics));
        }
        if (data.ok === false && parts.length === 0) {
          parts.push("Run failed. See diagnostics above.");
        }
        show(parts.join("\n\n") || "Done.");
      })
      .catch(function (err) {
        statusEl.textContent = "Playground API status: not reachable (" + err.message + ").";
        show(API_UNREACHABLE);
      })
      .finally(function () {
        setBusy(false);
      });
  }

  function checkSource() {
    var source = sourceEl.value;
    setBusy(true);
    show("Checking…");
    statusEl.textContent = "Playground API status: contacting…";
    postJson("/api/check", { source: source })
      .then(function (data) {
        statusEl.textContent = "Playground API status: reachable.";
        var diagnostics = data.diagnostics || [];
        var header = data.ok === false ? "Check failed:" : "Check passed:";
        show(header + "\n" + formatDiagnostics(diagnostics));
      })
      .catch(function (err) {
        statusEl.textContent = "Playground API status: not reachable (" + err.message + ").";
        show(API_UNREACHABLE);
      })
      .finally(function () {
        setBusy(false);
      });
  }

  runBtn.addEventListener("click", runSource);
  checkBtn.addEventListener("click", checkSource);
  resetBtn.addEventListener("click", function () {
    sourceEl.value = DEFAULT_SOURCE;
    if (exampleSelect) {
      exampleSelect.value = "hello";
    }
    show("Press Run or Check to see results here.");
    sourceEl.focus();
  });
  if (exampleSelect) {
    exampleSelect.addEventListener("change", function () {
      var src = EXAMPLES[exampleSelect.value];
      if (src !== undefined) {
        sourceEl.value = src;
        show("Example loaded: " + exampleSelect.value +
          ". Press Run or Check to see results here.");
        sourceEl.focus();
      }
    });
  }
})();
