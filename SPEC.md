# Lattice — Language Specification (v0.1, SLRB Labs)

Author: Bhanu Prakash Bathini (Bbathini57@gmail.com), SLRB Labs. License: Apache-2.0.
Original work. Inspired by Truss concepts only (contracts, providers, proofs); no Truss code copied.

## 1. Files, packages, CLI
- Source files end `.lat`. Package root has `lattice.toml`:
  ```toml
  [package]
  name = "hello-world"
  version = "0.1.0"
  authors = ["Bhanu Prakash Bathini <Bbathini57@gmail.com>"]
  [dependencies]
  # provider bindings: contract = "provider-package:ProviderName"
  ```
- CLI binary/command: `lat`. `python -m lattice` equivalent.
- Commands: `lat --version`, `lat init NAME`, `lat check FILE...`, `lat run FILE [args]`,
  `lat build FILE -o OUT.py`, `lat test [DIR]`, `lat fmt FILE...`, `lat doc FILE...`,
  `lat proof update|check|inspect FILE...`, `lat serve [--port 18770]`.

## 2. Lexical
- Comments: `// line`, `/* block */`. Identifiers `[A-Za-z_][A-Za-z0-9_]*`.
- Keywords: `fn let mut struct enum contract impl requires ensures terminates
  decreases effects read write io net alloc if else while for in return match
  true false Some None Ok Err unsafe use pub`
- Literals: integers (decimal, `0x` hex), strings `"..."` with `\" \\ \n \t`,
  booleans, list `[1, 2]`, map `{"a": 1}`.
- Operators: `+ - * / % == != < <= > >= && || !`, assignment `=`, `+= -=`,
  `->`, `:`, `;`, `,`, `.`, `&`, `&mut` (in types only), `..` (range in for).

## 3. Types
`Int` (unbounded), `UInt64` (0..2^64-1, checked), `Bool`, `Str`,
`List[T]`, `Map[K, V]`, `Slice[T]`, `Option[T]`, `Result[T, E]`,
named structs/enums, `&T`, `&mut T`. No null, no unchecked casts.
Casts only via explicit checked functions, e.g. `int_to_u64(x)` (returns
`Result[UInt64, Str]`).

## 4. Declarations
```lat
// contract: names in requires/ensures refer to parameters and `result`
contract Sorted {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}

fn sort(xs: List[Int]) -> List[Int] contract Sorted {
  let mut out: List[Int] = xs
  // ... body
  return out
}

// struct / enum
struct Point { x: Int, y: Int }
enum Shape { Circle(Int), Rect(Int, Int) }

// provider: an implementation of a contract
impl FastSort of Sorted {
  fn sort(xs: List[Int]) -> List[Int] { return sort(xs) }
}
```
- `fn` header: `fn name(p: T, ...) -> Ret effects { io, net } contract Name { body }`
  `effects {...}` and `contract Name` are each optional. Default effects: `{}` (pure).
  `-> Ret` may be omitted for `()` (no return value).
- `pub fn` marks an exported function. `use std::sort;` imports a stdlib module
  (also usable as `std::sort::...` — parser must accept both; interpreter resolves
  `std::*` to the Python stdlib implementation in `src/lattice/stdlib_py/`).
- `unsafe { stmts }` is an escape hatch: allowed, counted in diagnostics,
  and any function containing it is marked `unsafe_count > 0` in proof files.

## 5. Statements
```lat
let x: Int = 1
let mut y = 2
y = y + 1
y += 1
if x > 0 { ... } else { ... }
while x > 0 decreases x { x = x - 1 }
for i in 0..n { ... }
for v in xs { ... }
return expr
return
match v { Some(x) => expr, None => expr, _ => expr }
expr;            // expression statement
```
- `while` may carry `decreases <expr>`; recursion must have a `decreases`
  annotation on the function (`terminates decreases <expr>` in its contract,
  or `fn f(...) decreases n { }`). A `while` without `decreases` is a
  verification warning, not an error, unless the enclosing contract declares
  `terminates`.
- `match` arms: patterns are literals, `Some(x)`, `None`, `Ok(x)`, `Err(e)`,
  `Variant(args)`, identifiers (bind), `_`. Arms use `=> expr` or `=> { stmts }`.

## 6. Expressions
Literals, identifiers, `f(a, b)`, `obj.field`, `xs[i]`, `xs[i] = v` (statement form),
binary/unary ops, `len(x)`, `print(x)` (effect `io`), string interpolation is NOT
supported (use `+` concatenation / `str(x)`), list/map indexing, struct
construction `Point { x: 1, y: 2 }`, enum construction `Shape::Circle(3)`,
method-style calls `xs.push(v)` for List (desugars to builtin), `Some(x)`,
`None`, `Ok(x)`, `Err("msg")`, `if` as expression is NOT supported (use statements),
`match` as expression IS supported.

## 7. Builtins (with contracts, effect-tagged)
`len(x) -> Int` pure; `print(x) -> ()` effect `io`; `str(x) -> Str` pure;
`push(xs, v)` / `xs.push(v)` effect `alloc`; `pop(xs)`; `contains(xs, v)`;
`keys(m)`, `values(m)`; `sha256(s: Str) -> Str` pure (stdlib); `int_to_u64`,
`u64_to_int`; `assert(cond, msg)` effect none, aborts on failure at runtime.

## 8. Checkers (all must be real, not stubs)
- Type checker: bidirectional, infers `let` types when omitted, rejects
  mismatches, arity errors, unknown names, indexing non-indexables, `&`/`&mut`
  misuse. Diagnostics carry file:line:col, code (e.g. `E1001`), message, span.
- Borrow checker (flow-based, tractable): track moved values (List/Map/Str/struct
  values are moved on assignment/call unless `&` borrowed); one `&mut` borrow OR
  many `&` borrows live at a time; use-after-move is an error `E2001`;
  conflicting borrows `E2002`. Scalar Int/Bool/UInt64 are `Copy`.
- Effect checker: every call's callee effects must be a subset of the caller's
  declared effects (transitively through the call graph); `print`/net calls in a
  pure function are errors `E3001`. `unsafe` blocks do not silence effect errors.
- Verifier: for each contract, translate `requires`/`ensures` over Int/Bool and
  `len(...)` into Z3 when available, else the built-in interval/length checker.
  Status per contract: `proved` / `failed` / `unknown` / `unsafe-skipped`.
  `lat check` REJECTS (non-zero exit) any `failed` contract unless the function
  is inside an `unsafe` block / marked unsafe — then it reports loudly and counts it.
  Termination: `decreases` metric must strictly decrease on every loop iteration
  / recursive call (checked structurally + by Z3 when possible).

## 9. Proofs (`.latproof` JSON)
- `lat proof update FILE` writes `FILE.latproof` next to the source:
  `{"format": "lattice-proof/1", "source": "<name>", "source_sha256": "...",
  "contracts": [{"name": ..., "status": "proved|failed|unknown|unsafe-skipped",
  "method": "z3|fallback|none", "unsafe_count": 0, "checked_at": "<ISO UTC>"}],
  "prev_hash": "<sha256 of previous proof file or 0*64>", "hash": "<sha256 over canonical JSON without hash>"}`
- `lat proof check FILE` recomputes the source hash, re-verifies every contract,
  and verifies the hash chain; exit non-zero on any mismatch/failure.
- `lat proof inspect FILE` prints a human summary.

## 10. Interpreter
Tree-walking interpreter over the AST. Values: Python int/bool/str/list/dict,
Option = `("Some", v)` or `None`, Result = `("Ok", v)` / `("Err", e)`,
struct = dict with `__struct__` tag, enum = tuple `(Variant, args)`.
`UInt64` range-checked on construction/cast/arithmetic. `print` writes to stdout.
`lat run` executes `main()` (no args) or `main(args: List[Str])` if present;
exit code 0 on success, 1 on runtime error with a Lattice stack trace
(file:line:col + Lattice frame names).

## 11. Transpiler (`lat build`)
Emits readable, commented Python (one `.py` per `.lat` file, same basename),
with a header `# Generated by Lattice (SLRB Labs) — do not edit`, contracts as
docstrings + runtime `assert`s for `requires`/`ensures` where translatable,
`UInt64` as a checked wrapper class, Option/Result as small classes.
Generated code must actually run under system python3 (no z3 import).

## 12. Formatter (`lat fmt`)
Canonical: 4-space indent, one blank line between top-level items, spaces around
binary operators, trailing newline, sorted `use` lines. Idempotent: `fmt(fmt(x)) == fmt(x)`.
Implemented as an AST pretty-printer (parse -> print), so it also validates syntax.

## 13. Diagnostics
Text form: `file.lat:3:5: error[E1001]: message`. `--format json` emits
`{"diagnostics": [{"file":..., "line":..., "col":..., "code":..., "severity":...,
"message":...}], "ok": false}`. Exit codes: 0 ok, 1 check/verify failure, 2 usage error.

## 14. Stdlib (`stdlib/`, one `.lat` file per module + `.latproof`)
Modules: `map`, `sort`, `sha256`, `json`, `http`, `crc32`, `bytebuffer`,
`slice`, `str`. Each: at least one contract, at least one `impl ... of ...`
provider, and a proof file. Python fallback implementations live in
`src/lattice/stdlib_py/` for the interpreter (`std::sha256::hex` etc.),
but the `.lat` source is the source of truth for contracts.

## 15. Tests
pytest, `tests/` mirroring the compiler: lexer/parser, types, borrow/effects,
verifier accept+reject, formatter idempotence, CLI end-to-end, stdlib proofs.
Run with `~/workspace/lattice/.venv/bin/pytest -q`. All green before a phase is claimed done.

## 16. `lat serve` (playground API)
`lat serve --port 18770` (default 18770, bind 127.0.0.1): stdlib-only HTTP server.
Endpoints: `GET /health` -> `{"ok": true, "version": ...}`; `POST /api/check`
`{"source": "..."}` -> diagnostics JSON; `POST /api/run` -> `{"ok":..., "stdout":...,
"diagnostics": [...]}` with a hard timeout (5 s) and a source-size cap (64 KiB);
no filesystem/network access from run code. The static site in `site/` calls it
(same-origin via Caddy reverse proxy).

## 17. Branding / IP
- SLRB Labs everywhere. CLI banner: `Lattice 0.1.0 — by SLRB Labs`.
- `ip/` pack: `ip/README.md`, `ip/design.md`, `ip/language-spec.md`,
  `ip/contract-proof-design.md`, `ip/architecture.md`, `ip/originality.md`.
- Deadline: 9 hours from 01:36 CST Dec 7 2026 -> ~10:38 AM CST Dec 7 2026.
- VPS: /opt/lattice exists; web 18090, API 18770; live
  https://lattice.187-4-213-4.sslip.io/ via Caddy (append-only, backup first,
  never touch the slrblabs.com block or /var/www/slrblabs).
