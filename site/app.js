// Lattice playground — talks to the `lat serve` API on the same origin.
// Endpoints: POST /api/run and POST /api/check, both taking {"source": "..."}.
// Degrades gracefully with a clear message when the API is not reachable.
(function () {
  "use strict";

  var DEFAULT_SOURCE = 'fn main() effects { io } {\n  print("Hello, Lattice!")\n}';

  var sourceEl = document.getElementById("source");
  var outputEl = document.getElementById("output");
  var statusEl = document.getElementById("api-status");
  var runBtn = document.getElementById("run-btn");
  var checkBtn = document.getElementById("check-btn");
  var resetBtn = document.getElementById("reset-btn");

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
    show("Press Run or Check to see results here.");
    sourceEl.focus();
  });
})();
