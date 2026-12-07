# Lattice — Language Specification (v0.1.0)

**Author:** Bhanu Prakash Bathini, SLRB Labs
**Date:** 2026-12-07
**License:** Apache-2.0

This document is the standalone, readable specification of the Lattice
language. It mirrors the binding specification in `../SPEC.md` (§2–8) and
covers the same ground in prose; where the two disagree, `../SPEC.md` is
authoritative and the disagreement should be reported as a bug.

Lattice is a contract-first programming language for agent-written
software. A Lattice program states what its functions must do, in
machine-checked contracts, and the compiler verifies the implementations
against those contracts. Source files end in `.lat` and are grouped into
packages.

## 1. Files, packages, and the `lat` command

A Lattice package is a directory whose root contains a `lattice.toml`
manifest naming the package, its version, and its authors, plus any
dependency bindings. A dependency binding maps a contract to a provider
package that implements it, written as `contract =
"provider-package:ProviderName"` under `[dependencies]`.

The command-line tool is `lat` (`python -m lattice` is equivalent). Its
commands are:

| Command | Meaning |
| ------- | ------- |
| `lat --version` | Print the Lattice version. |
| `lat init NAME` | Create a new package named `NAME`. |
| `lat check FILE...` | Type-, borrow-, and effect-check files and verify their contracts. |
| `lat run FILE [args]` | Run a file's `main` function. |
| `lat build FILE -o OUT.py` | Transpile a file to readable Python. |
| `lat test [DIR]` | Run the package's tests. |
| `lat fmt FILE...` | Format files canonically. |
| `lat doc FILE...` | Generate documentation from files. |
| `lat proof update \| check \| inspect FILE...` | Manage `.latproof` proof certificates. |
| `lat serve [--port 18770]` | Start the playground API server (default port 18770). |

The CLI banner reads `Lattice 0.1.0 — by SLRB Labs`.

## 2. Lexical structure

**Comments.** Line comments start with `//` and run to the end of the
line. Block comments are delimited by `/*` and `*/`.

**Identifiers.** An identifier starts with a letter or underscore and
continues with letters, digits, or underscores: `[A-Za-z_][A-Za-z0-9_]*`.

**Keywords.** The reserved words are: `fn let mut struct enum contract
impl requires ensures terminates decreases effects read write io net alloc
if else while for in return match true false Some None Ok Err unsafe use
pub`.

**Literals.** Integer literals are decimal or hexadecimal (with a `0x`
prefix). String literals use double quotes and support the escapes `\"`,
`\\`, `\n`, and `\t`. Boolean literals are `true` and `false`. List
literals are written `[1, 2]` and map literals `{"a": 1}`.

**Operators and punctuation.** Arithmetic and comparison: `+ - * / % ==
!= < <= > >=`; logic: `&& || !`; assignment: `=`, `+=`, `-=`; also `->`,
`:`, `;`, `,`, `.`, `&`, `&mut` (in types only), and `..` (range in `for`
loops). There is no string interpolation: build strings with `+`
concatenation and `str(x)`.

## 3. Types

Lattice is statically typed, with no null and no unchecked casts.

| Type | Meaning |
| ---- | ------- |
| `Int` | Unbounded integer. |
| `UInt64` | Integer in `0..2^64-1`, range-checked on construction, cast, and arithmetic. |
| `Bool` | Boolean. |
| `Str` | String. |
| `List[T]` | Ordered list of `T`. |
| `Map[K, V]` | Map from keys of type `K` to values of type `V`. |
| `Slice[T]` | A view over a contiguous range of a list. |
| `Option[T]` | `Some(x)` or `None`. |
| `Result[T, E]` | `Ok(x)` or `Err(e)`. |
| Named structs and enums | User-declared aggregate types. |
| `&T`, `&mut T` | Shared and exclusive borrows. |

Casts are only ever explicit and checked. For example, `int_to_u64(x)`
converts an `Int` to a `UInt64` and returns a `Result[UInt64, Str]` that
is `Err` when the value is out of range, so a failed cast is a value the
program must handle, never a crash or a silent wrap.

## 4. Declarations

### 4.1 Contracts

A contract names the obligations of any function that claims it:

```lat
contract Sorted {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}
```

Inside a contract, `requires` and `ensures` clauses refer to the
function's parameters by name and to its return value as `result`.
`terminates decreases <expr>` names the termination metric: an expression
that must strictly decrease on every loop iteration and recursive call.
`effects { ... }` names the effect budget the function may use, drawn from
`read`, `write`, `io`, `net`, `alloc`. Every clause is optional, but a
contract with no clauses is a contract in name only and should not be
written.

### 4.2 Functions

A function header gives the name, parameters with types, an optional
return type, optional effects, and an optional contract:

```lat
fn sort(xs: List[Int]) -> List[Int] contract Sorted {
  let mut out: List[Int] = xs
  return out
}
```

The general shape is `fn name(p: T, ...) -> Ret effects { io, net }
contract Name { body }`. Both the `effects {...}` clause and the
`contract Name` clause are optional, and the `-> Ret` may be omitted when
the function returns nothing (the unit type `()`). When neither is given,
the function's declared effects default to `{}` — pure. A function
declared `pub fn` is exported from its package.

### 4.3 Structs and enums

```lat
struct Point { x: Int, y: Int }
enum Shape { Circle(Int), Rect(Int, Int) }
```

Struct values are constructed literally, `Point { x: 1, y: 2 }`, and enum
values with their variant path, `Shape::Circle(3)`.

### 4.4 Providers

A provider is an implementation of a contract. The `impl ... of ...`
declaration binds an implementation name to a contract name and supplies
the functions the contract requires:

```lat
impl FastSort of Sorted {
  fn sort(xs: List[Int]) -> List[Int] { return sort(xs) }
}
```

Providers are how Lattice swaps implementations: the contract is the
stable interface, and any provider that satisfies it — verified by the
same checkers — may be bound in `lattice.toml`.

### 4.5 Imports and the escape hatch

`use std::sort;` imports a standard-library module; the same module may
also be referenced by its full path, as in `std::sort::...`. The parser
accepts both forms, and the interpreter resolves `std::*` names to the
Python fallback implementations under `src/lattice/stdlib_py/` — but the
`.lat` source in `stdlib/` is the source of truth for contracts.

`unsafe { stmts }` is an escape hatch: it is allowed, it is counted in
diagnostics, and any function containing it is marked with
`unsafe_count > 0` in its proof file. `unsafe` never silences an effect
error and never turns a failed contract into a passed one; it only makes
the failure loud and visible. See `contract-proof-design.md` for the
policy.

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
expr;
```

`let` introduces an immutable binding; `let mut` introduces a mutable
one. A `let` without a type annotation has its type inferred by the type
checker. Assignment (`=`, `+=`, `-=`) targets a mutable binding or an
indexed element (`xs[i] = v`).

A `while` loop may carry a `decreases <expr>` annotation naming the
metric that must shrink each iteration. A `while` without `decreases` is
a verification warning, not an error — unless the enclosing contract
declares `terminates`, in which case the metric is required. Recursion
likewise needs a decreases annotation: either `terminates decreases
<expr>` in the function's contract, or a `decreases` clause on the
function itself (`fn f(...) decreases n { ... }`).

`for` loops iterate a range (`for i in 0..n`) or a collection (`for v in
xs`). `return expr` returns a value; bare `return` returns from a
function with no return value.

`match` arms match literals, `Some(x)`, `None`, `Ok(x)`, `Err(e)`,
`Variant(args)`, a binding identifier, or the wildcard `_`. Each arm is
`=> expr` or `=> { stmts }`.

## 6. Expressions

Expressions are literals, identifiers, calls `f(a, b)`, field access
`obj.field`, indexing `xs[i]`, binary and unary operations, `len(x)`,
`print(x)` (effect `io`), `str(x)`, list and map indexing, struct
construction `Point { x: 1, y: 2 }`, enum construction
`Shape::Circle(3)`, method-style calls such as `xs.push(v)` for lists
(which desugar to the corresponding builtin), and the constructors
`Some(x)`, `None`, `Ok(x)`, `Err("msg")`.

Two things are deliberately absent. `if` is not an expression — use an
`if` statement. String interpolation is not supported — use `+`
concatenation and `str(x)`. `match`, by contrast, *is* an expression as
well as a statement, so a `match` may appear wherever a value is expected.

## 7. Builtins

Builtins carry contracts of their own and are effect-tagged:

| Builtin | Signature | Effect |
| ------- | --------- | ------ |
| `len(x)` | `-> Int` | pure |
| `print(x)` | `-> ()` | `io` |
| `str(x)` | `-> Str` | pure |
| `push(xs, v)` / `xs.push(v)` | appends `v` to `xs` | `alloc` |
| `pop(xs)` | removes and returns the last element | `alloc` |
| `contains(xs, v)` | `-> Bool` | pure |
| `keys(m)`, `values(m)` | keys / values of a map | pure |
| `sha256(s: Str)` | `-> Str` | pure (stdlib) |
| `int_to_u64`, `u64_to_int` | checked conversions, returning `Result` where fallible | pure |
| `assert(cond, msg)` | aborts at runtime if `cond` is false | none |

## 8. Checkers

Lattice's checkers are real and enforced — not stubs. Every diagnostic
carries a file, line, column, code (such as `E1001`), message, and span.

**Type checker.** Bidirectional: it infers the types of `let` bindings
when they are omitted and checks annotations where they are given. It
rejects type mismatches, wrong call arity, unknown names, indexing of
non-indexable values, and misuse of `&` / `&mut`.

**Borrow checker.** Flow-based and intentionally tractable. `List`,
`Map`, `Str`, and struct values move on assignment and on being passed to
a function, unless borrowed with `&`. Scalar `Int`, `Bool`, and `UInt64`
are `Copy` and never move. At any point, either one live `&mut` borrow or
any number of live `&` borrows may exist. Use-after-move is error
`E2001`; conflicting borrows are error `E2002`.

**Effect checker.** Every call's callee effects must be a subset of the
caller's declared effects, checked transitively through the call graph.
Calling `print` — or any network call — from a pure function is error
`E3001`. `unsafe` blocks do not silence effect errors.

**Verifier.** For each contract, the `requires` / `ensures` clauses over
integers, booleans, and `len(...)` are translated to Z3 when Z3 is
available; otherwise the built-in interval/length checker handles them.
Each contract receives a status: `proved`, `failed`, `unknown`, or
`unsafe-skipped`. `lat check` exits non-zero on any `failed` contract,
unless the function is inside an `unsafe` block or marked unsafe — in
which case the failure is reported loudly and counted, not hidden.
Termination is checked structurally and, when possible, by Z3: the
`decreases` metric must strictly decrease on every loop iteration and
recursive call.

## 9. Proofs, diagnostics, and exit codes

Proof certificates (`.latproof` JSON) record, per contract, the verdict,
the method that produced it (`z3`, `fallback`, or `none`), the unsafe
count, and a timestamp, hash-chained to the source file so a proof cannot
drift from the code it proved. `lat proof update` writes the certificate,
`lat proof check` recomputes the source hash, re-verifies every contract,
and verifies the hash chain, and `lat proof inspect` prints a human
summary. The full design is in `contract-proof-design.md`.

Diagnostics are printed as `file.lat:3:5: error[E1001]: message`. With
`--format json`, they are emitted as JSON with `diagnostics` entries
(`file`, `line`, `col`, `code`, `severity`, `message`) and an `ok` flag.
Exit codes: `0` ok, `1` check/verify failure, `2` usage error.
