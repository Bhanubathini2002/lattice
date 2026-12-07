# Lattice — Originality Statement

**Author:** Bhanu Prakash Bathini, SLRB Labs
**Date:** 2026-12-07
**License:** Apache-2.0

## 1. The statement

All Lattice code, prose, and design documents in this repository are
original work by SLRB Labs, written by Bhanu Prakash Bathini, on
2026-12-07. Lattice is a new programming language designed and implemented
from scratch: its grammar, type system, contract system, checkers,
verifier integration, interpreter, transpiler, formatter, standard
library, documentation, and website were all authored for this project.

## 2. What inspired Lattice — and what did not happen

Lattice is inspired, at the level of public concepts only, by Truss
(`finiteloop/truss`), a public project whose ideas — contracts on
functions, swappable providers implementing those contracts, and
machine-checked proofs attached to code — are described in its public
documentation. The inspiration is conceptual: the idea that a function's
contract should be checkable, and that different implementations should be
able to satisfy the same contract.

That is the full extent of the relationship. Specifically:

- **No Truss code was copied.** No source file, snippet, or code fragment
  from Truss — or from any other project — appears in this repository.
- **No Truss text was copied.** No documentation, comment, error message,
  or specification sentence from Truss appears here. Every document in
  `ip/` and `docs/` was written in the author's own words for Lattice.
- **No Truss assets were copied.** No logos, icons, images, stylesheets,
  or other assets from Truss or any other project are used. The site in
  `site/` is hand-written, self-contained, and uses system fonts only.
- **No Truss repository was cloned** as part of building Lattice. The
  language was designed spec-first: `SPEC.md` was written, and the
  implementation, documentation, and site were built to that spec.
- **No Truss license obligations are triggered.** Because nothing was
  copied, there is nothing to attribute under Truss's license and no
  derived-work relationship. Lattice is released under Apache-2.0 as an
  independent work.

## 3. What Lattice shares with the wider field

Programming languages share ideas; that is normal and is not copying.
Lattice's individual mechanisms have well-known antecedents in the public
literature and in other languages, and naming them is a matter of honesty,
not derivation:

- Contracts (`requires`/`ensures`) descend from Design by Contract
  (Eiffel, and the broader contracts literature).
- Move semantics and borrow rules descend from Rust's ownership model,
  simplified here to a flow-based checker.
- Effect systems are a long-standing research idea, present in languages
  from Koka to modern effect-typed designs.
- SMT-backed verification of contracts is the standard approach used by
  Dafny, SPARK, and others; Lattice uses Z3 as an optional backend.
- Hash-chained proof certificates are an application of ordinary
  cryptographic hashing to build artifacts.

None of these ideas was taken from any single implementation. Lattice's
combination — contract-first, ownership-lite, effects, Z3-optional
verification, and hash-chained `.latproof` certificates, in a Python
implementation targeting agent-written software — is its own design, and
its expression in code and prose is original.

## 4. How originality is maintained

1. **Spec-first design.** Features are designed in `SPEC.md` (and
   explained in `ip/`) before they are implemented. The spec is the
   authority; no implementation is copied in from elsewhere to "fill a
   gap".
2. **No cloning.** Contributors must not clone, vendor, or port code from
   other language projects into this repository. See `CONTRIBUTING.md`.
3. **Own-words documentation.** Every document in this repository is
   written for Lattice. Where an idea has a known source, it is named in
   prose (as in §3 above) rather than reproduced.
4. **Review.** Contributions are reviewed for originality as well as
   correctness; anything that looks copied from another project is
   rejected until its provenance is established.

## 5. Ownership and license

Lattice is owned by SLRB Labs. Copyright 2026 SLRB Labs / Bhanu Prakash
Bathini. The work is released under the Apache License, Version 2.0 (see
`../LICENSE`). Contributions are accepted under the same license; see
`../CONTRIBUTING.md`.
