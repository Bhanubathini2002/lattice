# Lattice Standard Library (v0.1.0)

> Status note (2026-12-07): the `stdlib/` directory does not exist yet —
> the compiler workstream is building it. **Every module below is marked
> "in progress, v0.1.0"** and none of them should be treated as
> implemented until its `.lat` source and `.latproof` land in `stdlib/`
> and its tests pass. This page will be updated module by module as that
> happens. The signatures and contracts below are the specified interface,
> from `SPEC.md` §14 and §7.

Each module is one `.lat` file under `stdlib/` plus its `.latproof`,
carries at least one contract and at least one `impl ... of ...`
provider, and has a Python fallback implementation under
`src/lattice/stdlib_py/` for the interpreter. The `.lat` source is the
source of truth for contracts.

Import a module with `use std::sort;` or refer to it by full path, as in
`std::sort::...`.

## Module table

| Module | Purpose | Status (2026-12-07) |
| ------ | ------- | ------------------- |
| `map` | Map construction and access helpers | in progress, v0.1.0 |
| `sort` | Contract-checked sorting | in progress, v0.1.0 |
| `sha256` | SHA-256 hashing | in progress, v0.1.0 |
| `json` | JSON parsing and serialization | in progress, v0.1.0 |
| `http` | HTTP client (effect `net`) | in progress, v0.1.0 |
| `crc32` | CRC-32 checksums | in progress, v0.1.0 |
| `bytebuffer` | Byte buffers and binary reads/writes | in progress, v0.1.0 |
| `slice` | Slices over lists | in progress, v0.1.0 |
| `str` | String helpers | in progress, v0.1.0 |

## Builtins (available without import)

These are specified in `SPEC.md` §7 and are part of the language core,
not a module:

| Function | Signature | Effect | Contract summary |
| -------- | --------- | ------ | ---------------- |
| `len(x)` | `-> Int` | pure | Result is `>= 0`; equals the element count of `x`. |
| `print(x)` | `-> ()` | `io` | Writes `x` to stdout. |
| `str(x)` | `-> Str` | pure | String representation of `x`. |
| `push(xs, v)` / `xs.push(v)` | appends `v` | `alloc` | Result length is the old length + 1. |
| `pop(xs)` | removes last element | `alloc` | Result length is the old length − 1. |
| `contains(xs, v)` | `-> Bool` | pure | True exactly when `v` occurs in `xs`. |
| `keys(m)` / `values(m)` | keys / values of `m` | pure | Lengths equal the map size. |
| `sha256(s)` | `Str -> Str` | pure | Result is the 64-character hex digest of `s`. |
| `int_to_u64(x)` | `Int -> Result[UInt64, Str]` | pure | `Ok` exactly when `0 <= x < 2^64`; otherwise `Err`. |
| `u64_to_int(x)` | `UInt64 -> Int` | pure | Exact conversion; always succeeds. |
| `assert(cond, msg)` | aborts on false `cond` | none | Aborts at runtime when `cond` is false. |

## `sort` — contract-checked sorting

```lat
contract Sorted {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}

fn sort(xs: List[Int]) -> List[Int] contract Sorted
```

The contract promises the result has the same length as the input and
that sorting terminates. The full sortedness postcondition (the result
is ordered) is specified in the module's own contract once the module
lands. Status: in progress, v0.1.0.

## `sha256` — hashing

```lat
fn hex(s: Str) -> Str
```

Returns the 64-character lowercase hex SHA-256 digest of `s`. Pure; the
builtin `sha256(s)` exposes the same operation without an import.
Status: in progress, v0.1.0.

## `map` — map helpers

Helpers for building and querying `Map[K, V]` values, including
construction, lookup returning `Option[V]`, and key/value enumeration.
Status: in progress, v0.1.0.

## `json` — JSON

Parsing JSON text into Lattice values (`Result` on malformed input) and
serializing Lattice values back to JSON text. Parsing untrusted input
returns `Err` rather than aborting. Status: in progress, v0.1.0.

## `http` — HTTP client

Effect `net`. Functions for issuing HTTP requests and receiving
responses; every function that touches the network declares the `net`
effect, so a pure function cannot call it — the effect checker enforces
this (`E3001`). Status: in progress, v0.1.0.

## `crc32` — checksums

CRC-32 of a string or byte buffer, returning a `UInt64`. Pure.
Status: in progress, v0.1.0.

## `bytebuffer` — binary buffers

A mutable byte buffer with checked reads and writes; out-of-range access
returns `Err` rather than reading past the end. Status: in progress,
v0.1.0.

## `slice` — slices

`Slice[T]` views over lists: construction from a list and range, length,
and indexed access, all bounds-checked. Status: in progress, v0.1.0.

## `str` — string helpers

String operations beyond concatenation: splitting, joining, searching,
and case conversion, all pure. Status: in progress, v0.1.0.
