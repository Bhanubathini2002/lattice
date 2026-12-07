# Lattice Standard Library (v0.1.0)

> Status (2026-12-07, Phase 4): all nine modules below are implemented
> — each has a `.lat` source and a `.latproof` in `stdlib/`, passes
> `lat check` and `lat proof check`, and is exercised by
> `tests/test_stdlib.py`. Proof statuses are the real verdicts from the
> `.latproof` files: `sort`'s `Sorted` contract is **proved**
> (fallback method); every other contract is **unknown** — the verifier
> cannot model `Str` lengths, `Map` operations, or struct fields yet,
> so it neither proves nor fails them. No contract is `failed`.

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
| `map` | Map construction and access helpers | implemented; `MapSize` unknown |
| `sort` | Contract-checked sorting | implemented; `Sorted` **proved** (fallback) |
| `sha256` | SHA-256 hashing | implemented; `HashLen` unknown |
| `json` | JSON parsing and serialization | implemented; `JsonRoundtrip` unknown |
| `http` | HTTP message framing (no network) | implemented; `BuildLonger`, `StatusReasonNonEmpty` unknown |
| `crc32` | CRC-32 checksums | implemented; `CrcRange` unknown |
| `bytebuffer` | Byte buffers and binary reads/writes | implemented; `BufLen`, `BufLenNonNeg` unknown |
| `slice` | Slices over lists | implemented; `SliceLen` unknown |
| `str` | String helpers | implemented; `SplitNonEmpty`, `TrimShorter` unknown |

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

```text
contract Sorted {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}

fn sort(xs: List[Int]) -> List[Int] contract Sorted
```
(signature only — the full implementation lives in `stdlib/sort.lat`.)

The contract promises the result has the same length as the input and
that sorting terminates. Status: implemented; `Sorted` **proved**
(fallback). The module also exposes `sorted_ints` /
`sorted_strs`, which dispatch to the Python `std::sort` implementation.
The full sortedness postcondition (the result is ordered) is not yet
expressed in the contract — the verifier cannot state it over lists —
so it is checked by tests, not by proof.

## `sha256` — hashing

```text
fn hex(s: Str) -> Str
```
(signature only — the full implementation lives in `stdlib/sha256.lat`.)

Returns the 64-character lowercase hex SHA-256 digest of `s`. Pure; the
builtin `sha256(s)` exposes the same operation without an import. The
module also provides `is_hex64` (checks the 64-hex-character shape).
Status: implemented; `HashLen` unknown.

## `map` — map helpers

Helpers for querying `Map[Str, Int]` values: `size`, `contains_key`,
`get_opt` (lookup returning `Option[Int]`), `get_or` (lookup with a
default), and `keys_of` / `values_of` enumeration.
Status: implemented; `MapSize` unknown.

Limitation (v0.1.0): there is no returning `put` — the borrow checker
moves a map through `std::map::set` (and `get`), so a function that
updates a map cannot hand it back afterwards. Mutation through the
`std::map::set` fallback exists but consumes the map; a usable
in-place or returning `put` is not in v0.1.0.

## `json` — JSON

Serializing Lattice values to JSON text (`encode_ints`, `encode_str`)
and parsing JSON text back (`decode_text`, which returns the `str` of
the decoded value; `roundtrip_ints` checks encode-then-decode equality).
Status: implemented; `JsonRoundtrip` unknown.

Limitation (v0.1.0): `decode` assumes valid JSON — malformed input is
a runtime error, not an `Err` value. An `Err`-returning parse of
untrusted input is not in v0.1.0.

## `http` — HTTP framing

Pure message framing, no network: `parse_request` (request line,
`Host` header, body), `parse_response` (status code, reason, body),
`build_response`, and `status_reason`. Every function is pure string
work over `Str`; none declares the `net` effect because none touches
the network.
Status: implemented; `BuildLonger`, `StatusReasonNonEmpty` unknown.

Limitation (v0.1.0): a real HTTP client that issues requests over the
network (effect `net`) is not in v0.1.0 — only framing is.

## `crc32` — checksums

CRC-32 of a string, returning a `UInt64` (`crc32_of`) or its `Int`
conversion (`crc32_as_int`). Pure.
Status: implemented; `CrcRange` unknown.

## `bytebuffer` — binary buffers

A mutable byte buffer (`Buf { data: List[UInt64], len: Int }`) with
checked reads and writes; out-of-range access returns `Err` rather
than reading past the end (`read_u8` / `write_u8`, `new_buf`,
`buf_len`). Status: implemented; `BufLen`, `BufLenNonNeg` unknown.

## `slice` — slices

`SliceView` views over lists: construction from a list and range
(`make`, bounds-checked, returns `Result`), length (`slice_len`),
indexed access (`get`, returns `Option[Int]`), and copying back out
(`to_list`), all bounds-checked.
Status: implemented; `SliceLen` unknown.

## `str` — string helpers

String operations beyond concatenation: splitting (`split`), joining
(`join`), searching (`contains_str`, `starts_with`), trimming (`trim`),
and case conversion (`to_upper`), all pure.
Status: implemented; `SplitNonEmpty`, `TrimShorter` unknown.
