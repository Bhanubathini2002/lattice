# Changelog

All notable changes to Lattice will be documented in this file. The
format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.0] — Unreleased (2026-12-07)

First public version of Lattice, a contract-first programming language
for agent-written software, by SLRB Labs.

### Added

- Language specification (`SPEC.md`): `.lat` source files, `lattice.toml`
  packages, and the `lat` CLI (`init`, `check`, `run`, `build`, `test`,
  `fmt`, `doc`, `proof update` / `check` / `inspect`, `serve`, `--version`).
- Contract-first design: `contract` blocks (`requires`, `ensures`,
  `terminates decreases`, `effects`), and `impl ... of ...` providers.
- Type system: `Int`, `UInt64`, `Bool`, `Str`, `List[T]`, `Map[K, V]`,
  `Slice[T]`, `Option[T]`, `Result[T, E]`, structs, enums, `&T` / `&mut T`
  borrows; no null, no unchecked casts.
- Checkers: bidirectional type checker, flow-based borrow checker,
  transitive effect checker, and a Z3-optional verifier (built-in
  interval/length fallback when Z3 is absent).
- `.latproof` JSON proof certificates, hash-chained to their source.
- Tree-walking interpreter (`lat run`) and transpiler to readable Python
  (`lat build`).
- Deterministic formatter (`lat fmt`), idempotent by construction.
- Standard library specification: `map`, `sort`, `sha256`, `json`,
  `http`, `crc32`, `bytebuffer`, `slice`, `str` (in progress, v0.1.0).
- Playground API (`lat serve`, port 18770): `GET /health`,
  `POST /api/check`, `POST /api/run` (5 s timeout, 64 KiB source cap).
- Documentation: language guide, compiler design, stdlib reference,
  agent guide, and the `lattice-package-author` agent skill.
- IP pack (`ip/`): design document, language spec, contract/proof
  design, architecture, and originality statement.
- Static landing site (`site/`), deploying at
  https://lattice.187-4-213-4.sslip.io/.

### Status

v0.1.0 is under active development. The specification, documentation,
IP pack, and site in this release are complete as written; the compiler
implementation and stdlib modules are being built in parallel and are
not yet complete. No benchmarks or performance claims are made.
