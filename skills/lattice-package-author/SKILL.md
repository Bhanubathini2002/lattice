# lattice-package-author

## Name

lattice-package-author

## Description

Teach an agent to write verified Lattice packages: contract-first
Lattice code (`.lat` files, `lattice.toml`, `lat` CLI) whose functions
carry machine-checked contracts, pass the type/borrow/effect checkers,
and produce green `.latproof` certificates. Use when the user asks for
Lattice code, a Lattice package, a verified function, a Lattice port of
an algorithm, or help fixing Lattice diagnostics or contract failures.
Do not use for other languages; Lattice syntax is not Rust, Python, or
TypeScript, even where it resembles them.

Lattice is a new language (v0.1.0) under active development by SLRB Labs.
There is no string interpolation, `if` is a statement (never an
expression), and contracts are checked, not decorative.

## When to use

- Writing a new Lattice package or function.
- Adding a contract (or a provider `impl ... of ...`) to existing code.
- Fixing `lat check` diagnostics or a failed/`unknown` contract verdict.
- Updating or re-checking a `.latproof` certificate.
- Reviewing Lattice code for contract, ownership, or effect errors.

## Workflow

1. **Read the spec first.** The binding spec is `SPEC.md` in the repo
   root. The readable guides are `docs/language-guide.md` (syntax and
   examples), `docs/agent-guide.md` (agent workflow), and
   `docs/stdlib.md` (stdlib status — all nine modules are implemented
   in v0.1.0; check it before claiming a function exists, and note what
   is explicitly not in v0.1.0: returning map `put`, `Err`-returning
   JSON parse, a network HTTP client).
2. **Contract before body.** Write the `contract` block first:
   `requires`, `ensures` (referring to parameters and `result`),
   `terminates decreases <expr>`, `effects { ... }`. Then declare the
   function with the contract clause. Then write the body.
3. **Write deterministic code.** 4-space indent, one blank line between
   top-level items, `let` immutable / `let mut` only when mutated, types
   annotated at boundaries, `use` lines sorted. Run `lat fmt` before
   every check.
4. **Verification loop.** Run, in order:
   `lat fmt FILE...`, `lat check FILE...`, fix diagnostics one at a time,
   `lat proof update FILE...`, `lat proof check FILE...`, `lat test`.
   Do not declare the work done until `lat check` exits 0, `lat proof
   check` passes, and `lat test` is green.
5. **Never fake green.** Do not delete a failing contract, do not wrap a
   body in `unsafe` to silence a failure, and do not claim a proof the
   certificate does not show. A wrong contract is fixed by correcting
   it explicitly, with a reason — never by deleting it.
6. **Report honestly.** State the contract verdicts (`proved` /
   `failed` / `unknown` / `unsafe-skipped`) and the method (`z3` /
   `fallback` / `none`) for each contract. If Z3 is absent, say so.

## Lattice syntax cheat-sheet

```lat
// package manifest: lattice.toml with [package] name/version/authors
// and [dependencies] contract = "provider-package:ProviderName"

use std::sort;

contract Sorted {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}

fn sort(xs: List[Int]) -> List[Int] contract Sorted {
  let mut out: List[Int] = xs
  return out
}

impl FastSort of Sorted {
  fn sort(xs: List[Int]) -> List[Int] effects { read, alloc } { return sort(xs) }
}

struct Point { x: Int, y: Int }
enum Shape { Circle(Int), Rect(Int, Int) }

fn main() effects { io } {
  print("Hello, Lattice!")
}
```

- Types: `Int`, `UInt64`, `Bool`, `Str`, `List[T]`, `Map[K, V]`,
  `Slice[T]`, `Option[T]`, `Result[T, E]`, structs, enums, `&T`, `&mut T`.
- Statements: `let x: Int = 1`, `let mut y = 2`, `y = y + 1`, `y += 1`,
  `if c { ... } else { ... }`, `while c decreases m { ... }`,
  `for i in 0..n { ... }`, `for v in xs { ... }`, `return expr`,
  `return`, `match v { Some(x) => expr, None => expr, _ => expr }`.
- Expressions: literals, calls, `obj.field`, `xs[i]`, `len(x)`,
  `print(x)`, `str(x)`, `Point { x: 1, y: 2 }`, `Shape::Circle(3)`,
  `xs.push(v)`, `Some(x)`, `None`, `Ok(x)`, `Err("msg")`, `match` (as an
  expression too). No string interpolation; no `if` as an expression.
- Builtins: `len`, `print` (`io`), `str`, `push`/`pop` (`alloc`),
  `contains`, `keys`, `values`, `sha256`, `int_to_u64` /
  `u64_to_int` (checked, `Result` on failure), `assert(cond, msg)`.
- Effects: `read`, `write`, `io`, `net`, `alloc`. Default is `{}` (pure).
  A call's effects must be a subset of the caller's, transitively.
- `unsafe { stmts }` is allowed but counted; functions containing it are
  marked `unsafe_count > 0` and their contracts become
  `unsafe-skipped`. It never silences effect errors.

## Verification loop

```sh
lat fmt src/main.lat
lat check src/main.lat        # exit 0 = clean; 1 = check/verify failure
lat proof update src/main.lat # writes FILE.latproof
lat proof check src/main.lat  # re-verifies + checks the hash chain
lat proof inspect src/main.lat
lat test
lat run src/main.lat
lat build src/main.lat -o out.py
lat serve --port 18770        # playground API: /health, /api/check, /api/run
```

Diagnostics look like `file.lat:3:5: error[E1001]: message`; `--format
json` emits structured JSON.

## Pitfalls

- **Moves.** `List`, `Map`, `Str`, and struct values move on assignment
  and on calls. Borrowing (`&xs` with a `&List[Int]` parameter) keeps the
  value usable; using a moved value is `E2001`.
- **Borrows.** One live `&mut` or many live `&` — never both at once
  (`E2002`).
- **Effects.** `print` is `io`; a pure function that prints is `E3001`.
  Declare the effect or move the effect to the boundary (compute purely,
  print in `main`).
- **Termination.** Loops and recursion need a `decreases` metric;
  required inside a contract that declares `terminates`.
- **Errors as values.** Lookups return `Option[T]`; fallible operations
  return `Result[T, E]`. Handle both with `match`; `assert` is for
  invariants, not expected failures.
- **No interpolation, no `if`-expressions.** Use `+` / `str(x)` and
  `match` instead.
- **Stdlib status.** All nine stdlib modules (`map`, `sort`,
  `sha256`, `json`, `http`, `crc32`, `bytebuffer`, `slice`, `str`) are
  implemented in v0.1.0 with `.lat` source and `.latproof` in `stdlib/`.
  Only `sort`'s `Sorted` contract is proved; the rest are `unknown`.
  Check `docs/stdlib.md` for the per-module status and the explicit
  not-in-v0.1.0 list before using a function.
- **Do not invent.** No fake benchmarks, users, or performance claims.
  State only what is true: Lattice v0.1.0 is new, under active
  development, Python implementation, Z3-optional verification.
