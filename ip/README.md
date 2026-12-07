# Lattice — Intellectual Property Pack

**Owner:** SLRB Labs — Bhanu Prakash Bathini (Bbathini57@gmail.com)
**Date:** 2026-12-07
**Language version:** Lattice v0.1.0 (under active development)
**License:** Apache-2.0 (see `../LICENSE`)

This directory is the IP pack for Lattice: the original design, language,
contract/proof, and architecture documents for a brand-new programming
language written from scratch by SLRB Labs. It exists so that the ideas
behind Lattice — what the language is, why it is built the way it is, and
how its correctness guarantees work — are recorded in one place, in the
author's own words, independent of the implementation.

## Contents

| File | What it is |
| ---- | ---------- |
| `design.md` | Original design document: the problem Lattice solves, design goals, pillars, non-goals, and alternatives considered. |
| `language-spec.md` | Full standalone language specification in prose: lexical rules, types, declarations, statements, expressions, builtins, checkers, proofs, and diagnostics. Mirrors `../SPEC.md` §2–8 and is meant to be read without it. |
| `contract-proof-design.md` | Contract and proof system design: contract semantics, what the Z3 verifier proves versus the built-in fallback checker, the `.latproof` certificate format and hash chain, termination via `decreases`, and the `unsafe` escape-hatch policy. |
| `architecture.md` | Compiler architecture: the pipeline from lexer to interpreter/transpiler, the module map under `src/lattice/`, the `lat serve` API, the stdlib layout, the test strategy, and the VPS deployment topology. |
| `originality.md` | Originality statement: what is original, what (if anything) inspired it, and how originality is maintained. |

## How this pack relates to the rest of the repo

- `../SPEC.md` is the binding technical specification. The documents here
  explain and justify it; where they disagree, `SPEC.md` wins and the
  disagreement is a bug to fix in the pack, not in the spec.
- `../docs/` is the public user-facing documentation (language guide,
  compiler design, stdlib reference, agent guide). The `ip/` pack is the
  deeper record: design rationale and proof architecture that users do not
  need but maintainers and reviewers do.
- `../README.md` is the public front door. It links here; this file links
  back there. See also `../docs/language-guide.md` for worked examples.

## Status

Lattice v0.1.0 is a new language under active development by SLRB Labs.
The implementation is Python, the Z3 verifier is optional (a built-in
fallback checker covers the same contract surface when Z3 is absent), and
nothing in this pack claims benchmarks, users, or performance numbers —
those do not exist yet and will only be added when measured.
