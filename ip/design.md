# Lattice — Design Document

**Author:** Bhanu Prakash Bathini, SLRB Labs
**Date:** 2026-12-07
**Version:** v0.1.0 (draft — the language is under active development)

## 1. The problem

More and more software is now written by AI agents: an agent reads a task,
writes code, runs tests, and iterates. That loop is fast, but it has a
structural weakness. Tests only check the cases somebody thought to write,
and an agent that writes both the code and the tests can pass its own tests
while still being wrong. The failure mode is not "the agent is sloppy" —
it is that the feedback loop has no independent source of truth about what
the code is supposed to do.

Lattice attacks that weakness directly. Instead of asking an agent to write
code and then hoping tests catch mistakes, Lattice asks the author — human
or agent — to write down what the code must do *first*, as a machine-checked
contract, and then to write an implementation that the compiler verifies
against that contract. The contract is the source of truth. The verifier is
the independent check. The agent spends its effort once, at authoring time,
producing software that stays correct instead of software that merely passed
its own tests.

## 2. Design goals

1. **Contracts are first-class, not comments.** A contract (`requires`,
   `ensures`, `terminates`, `effects`) is part of the program, checked by
   the compiler, and shipped with the code. A function without a contract
   is allowed, but a function with one is verifiable.
2. **Verification must be real, not decorative.** Every contract gets a
   verdict — `proved`, `failed`, `unknown`, or `unsafe-skipped` — produced
   by an actual check (Z3 when available, a built-in checker otherwise).
   `lat check` rejects a failed contract. A verifier that never says no is
   a linter with better marketing.
3. **Implementations are swappable.** A contract names *what* must hold; an
   `impl ... of ...` provider names *how* it is done. Different providers
   can satisfy the same contract, so a slow obviously-correct implementation
   and a fast clever one can coexist behind one checked interface.
4. **Effects are visible.** A function declares what it may do — read,
   write, io, net, alloc — and the checker enforces it transitively. A pure
   function cannot secretly print or phone home. For agent-written code,
   where nobody read every line, this matters.
5. **Ownership without a borrow-checker PhD.** Lattice takes a deliberately
   small slice of ownership: values move by default, scalars copy, one
   mutable borrow or many shared borrows. Enough to catch use-after-move
   and aliasing bugs, simple enough to explain in a page.
6. **Determinism.** Same source, same result: a deterministic formatter
   (idempotent by construction), a tree-walking interpreter with no
   hidden state, and proof certificates that can be re-checked from the
   source alone.
7. **The language must be buildable now.** A Python implementation, a
   Z3-optional verifier, and a transpiler to readable Python mean the
   language can be used, tested, and deployed with tools that already
   exist, on the machine the author already has.

## 3. Pillars

### 3.1 Contract-first

Every interesting function starts with a contract block naming its
preconditions (`requires`), postconditions (`ensures`), termination argument
(`terminates decreases ...`), and effect budget (`effects { ... }`). The
contract is written before the body and is the thing the verifier checks.
Providers (`impl`) implement contracts, so the contract — not any one
implementation — is the unit of reuse.

### 3.2 Ownership-lite

`List`, `Map`, `Str`, and struct values move on assignment and on passing to
a function, unless borrowed with `&` (shared) or `&mut` (exclusive).
`Int`, `Bool`, and `UInt64` are `Copy` and never move. Use-after-move is a
hard error (`E2001`); conflicting borrows are a hard error (`E2002`). The
checker is flow-based and intentionally tractable: it tracks moves and
live borrows, not full lifetimes. The goal is catching real bugs in
agent-written code, not proving a lifetime calculus.

### 3.3 Effects

Effects are a small closed set: `read`, `write`, `io`, `net`, `alloc`.
Every call's effects must be a subset of its caller's declared effects,
checked transitively through the call graph. `print` is `io`; network calls
are `net`; pushing to a list is `alloc`. A pure function that calls `print`
is an error (`E3001`), and no `unsafe` block silences effect errors. The
effect system is the language's answer to "what can this code actually do
to the world?" — a question that matters more, not less, when the code was
written by an agent.

### 3.4 Verification

Contracts over integers, booleans, and `len(...)` are translated to Z3
when Z3 is installed. When it is not, a built-in interval/length checker
covers the same surface with less power: it can prove simple bounds and
length equalities and answers `unknown` where it cannot decide. Either way
the verdict is recorded in a `.latproof` certificate (see
`contract-proof-design.md`), hash-chained to the source so a proof cannot
silently drift away from the code it proved.

### 3.5 Determinism

The formatter is an AST pretty-printer, so formatting is a pure function
of the parsed program and is idempotent (`fmt(fmt(x)) == fmt(x)`). The
interpreter is a tree-walker with explicit value representations. The
`lat serve` playground caps source size (64 KiB) and run time (5 s) so
that a run is bounded and reproducible. Determinism is a feature for
agents: a deterministic tool gives the same answer every time, which is
what makes an automated check-then-fix loop converge instead of wander.

## 4. Non-goals

- **Lattice is not a systems language.** There is no manual memory
  management, no pointer arithmetic, no inline assembly, and no goal of
  competing with C, Rust, or Zig on raw performance.
- **Lattice is not a general-purpose replacement for Python.** The v0.1.0
  implementation *is* Python, and the transpiler *emits* Python. Lattice
  is a correctness layer on top of an ecosystem, not a rival to it.
- **Lattice does not prove arbitrary programs correct.** The verifier
  handles contracts over integers, booleans, and lengths. Anything richer
  gets `unknown`, honestly, instead of a fake proof.
- **Lattice does not sandbox the world.** The `lat serve` playground caps
  time and size and denies filesystem/network access to run code, but the
  language itself is not a security sandbox; `unsafe` exists precisely
  because some things cannot be checked.
- **Lattice does not hide its escape hatches.** `unsafe` blocks are
  allowed, counted in diagnostics, and recorded in proof files. The design
  prefers a loud, counted escape hatch to a silent one.

## 5. Alternatives considered

### Why a Python implementation?

The author is building alone, on a deadline, with a Python toolchain
already working (the reference implementation runs in a virtualenv, tests
run under pytest). A Python implementation means the lexer, parser,
checkers, interpreter, and transpiler are all written in one language the
author knows well, and the transpiler's output — readable Python — can run
anywhere Python runs, with no new runtime to install. The cost is
performance: a tree-walking interpreter in Python is not fast. That cost
is accepted for v0.1.0 because correctness tooling, not speed, is the
product. A faster backend (bytecode, or a compiled target) is future work,
not a v0.1.0 requirement.

### Why Z3-optional instead of Z3-required?

Z3 is the strongest practical tool for the contract domain Lattice targets,
but requiring it would make the language unusable on any machine where Z3
is not installed — including, at the time of writing, the author's own
deployment target, where the verifier runs with the fallback checker until
Z3 is provisioned. Making Z3 optional keeps `lat check` working everywhere
while rewarding machines that have Z3 with stronger proofs. The proof
certificate records which method produced each verdict (`z3`, `fallback`,
or `none`), so nobody mistakes a fallback verdict for a Z3 proof.

### Why not just use Rust's ownership or a dependent type system?

Full Rust-style lifetimes and a dependent type system would both be
stronger than what Lattice does — and both would be far harder to build,
to learn, and to target at agent authors. Lattice deliberately takes the
small, tractable slice: move semantics plus a simple borrow rule, and
contracts over integers and lengths rather than full dependent types. The
bet is that the tractable slice catches most of the bugs that actually
occur in agent-written code, and that a checker an agent can understand is
worth more than a checker it cannot.

### Why a transpiler to Python instead of a native backend?

Because the transpiler is the fastest route to *runnable* Lattice code
that a user can inspect: the generated Python is readable, commented, and
runs under system Python with no Z3 import. Contracts become docstrings
plus runtime `assert`s where translatable, so the guarantees survive into
the emitted code. A native backend would be a second large project; the
transpiler makes Lattice useful while the language is still young.

## 6. Open questions (v0.1.0 and beyond)

- How far can the fallback checker be pushed before it needs Z3 for
  ordinary contracts? (Measured later, not guessed now.)
- Should providers be selectable per call-site, or only per package?
  (Currently per package, via `lattice.toml` bindings.)
- What is the right module system beyond `use std::...`? (Deferred; the
  stdlib is the only module surface in v0.1.0.)
