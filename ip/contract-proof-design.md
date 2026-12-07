# Lattice — Contract & Proof System Design

**Author:** Bhanu Prakash Bathini, SLRB Labs
**Date:** 2026-12-07
**Version:** v0.1.0

## 1. What a contract means

A contract is a precise, checkable statement of what a function promises.
It has four parts:

- `requires` — preconditions. Facts the caller must establish before the
  call. Inside a contract, these refer to the function's parameters by
  name.
- `ensures` — postconditions. Facts the function guarantees when it
  returns normally. These refer to parameters and to the return value,
  named `result`.
- `terminates decreases <expr>` — the termination argument. The named
  expression is a metric that must strictly decrease on every loop
  iteration and every recursive call, and must be bounded below (it cannot
  decrease forever).
- `effects { ... }` — the effect budget. The function may use only the
  effects listed, drawn from `read`, `write`, `io`, `net`, `alloc`.

A contract is written before the body and is part of the program, not a
comment about it. A provider (`impl ... of ...`) claims to satisfy a
contract; the checkers decide whether the claim holds. The contract, not
any one implementation, is the unit of reuse and the unit of proof.

Example:

```lat
contract ReplaceKeepsLength {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}
```

## 2. Contract semantics

**Preconditions are the caller's obligation.** A call site must satisfy
the callee's `requires` clauses; a call that provably violates them is a
verification failure at the call site. At runtime, the transpiled Python
also asserts `requires` clauses where they are translatable, so a
violation that slips past static checking still fails loudly instead of
silently corrupting state.

**Postconditions are the implementation's obligation.** The body must
establish every `ensures` clause on every path that returns normally.
The verifier checks this by translating the contract and the body into
constraints (see §3) and asking whether the postcondition follows.

**Termination is an obligation, not a hope.** A function whose contract
declares `terminates` must come with a decreasing metric, and every loop
in it must either carry its own `decreases` annotation or be justified by
the function's metric. A `while` without `decreases` inside a terminating
contract is an error; outside one, it is a warning.

**Effects are a budget, not a description.** The effect checker verifies
transitively that everything a function calls fits inside its declared
budget. The contract's `effects` clause is the declared budget for any
function claiming that contract, and a function's own `effects` clause,
when present, must agree with it.

## 3. What Z3 proves vs. what the fallback checker proves

The verifier handles contracts over integers, booleans, and `len(...)`.
Both backends work on the same contract surface; they differ in power,
and the proof certificate records which one produced each verdict.

### 3.1 The Z3 backend (when Z3 is installed)

`requires` / `ensures` clauses are translated to Z3 terms: integer
variables for `Int` parameters and `result`, booleans for `Bool`, and
length variables for `len(x)` expressions, with the obvious constraints
(lengths are non-negative, list lengths are preserved by element-wise
operations, and so on). The verifier asks Z3 whether the postcondition
follows from the precondition plus a model of the body. Termination
metrics are checked the same way: the metric expression is translated,
and Z3 is asked whether it strictly decreases across each loop iteration
and recursive call.

Z3 answers `proved` when the implication holds, `failed` when it finds a
counterexample, and `unknown` when it cannot decide within its limits.

### 3.2 The built-in fallback checker (when Z3 is absent)

The fallback is an interval/length checker written for Lattice. It tracks
integer intervals and list lengths through the body: it knows that
`len(xs)` is non-negative, that appending grows a length by one, that a
loop over `0..len(xs)` visits every index, and similar small facts. It can
prove simple bounds and length equalities — the common case for v0.1.0
contracts — and answers `unknown` wherever its reasoning runs out. It
never guesses: an `unknown` is reported as `unknown`, never silently
upgraded to `proved`.

### 3.3 Verdicts

Every contract receives exactly one status:

| Status | Meaning |
| ------ | ------- |
| `proved` | The verifier established the contract. |
| `failed` | The verifier found a counterexample or a definite violation. |
| `unknown` | The verifier could not decide. |
| `unsafe-skipped` | The function contains `unsafe` and the contract was not verified. |

`lat check` exits non-zero on any `failed` contract. The one exception is
a function inside an `unsafe` block or otherwise marked unsafe: there the
failure is reported loudly and counted, but does not fail the build —
because the author has explicitly taken responsibility (see §5). An
`unknown` verdict does not fail `lat check`, but it is reported, and a
package full of `unknown`s is a package whose contracts are not doing
their job.

## 4. Proof certificates (`.latproof` JSON)

`lat proof update FILE` writes `FILE.latproof` next to the source. The
certificate is JSON with this shape:

```json
{
  "format": "lattice-proof/1",
  "source": "<name>",
  "source_sha256": "<sha256 of the source file>",
  "contracts": [
    {
      "name": "Sorted",
      "status": "proved",
      "method": "z3",
      "unsafe_count": 0,
      "checked_at": "<ISO UTC timestamp>"
    }
  ],
  "prev_hash": "<sha256 of the previous proof file, or 64 zeros>",
  "hash": "<sha256 over the canonical JSON without the hash field>"
}
```

Three properties matter:

1. **Bound to the source.** `source_sha256` ties the certificate to the
   exact source text. Editing the source without re-running `lat proof
   update` makes `lat proof check` fail: the stored hash no longer
   matches.
2. **Re-checkable.** `lat proof check FILE` recomputes the source hash,
   re-verifies every contract from scratch (with whatever verifier is
   available), and compares the fresh verdicts with the stored ones. A
   proof is only as good as its last re-check, and re-checking is cheap
   enough to do on every run.
3. **Hash-chained.** Each certificate carries `prev_hash`, the hash of the
   previous proof file for that source, and its own `hash` covers the
   canonical JSON of the whole certificate. The chain makes silent
   tampering detectable: rewriting history requires rewriting every later
   link. `lat proof inspect FILE` prints a human-readable summary of the
   chain head for review.

The certificate records the `method` per contract (`z3`, `fallback`, or
`none`) so a reader can tell a Z3 proof from a fallback proof at a
glance, and the `unsafe_count` so the escape hatches in a file are
counted in the open.

## 5. Termination via `decreases`

Termination is argued with an explicit metric, not inferred. The author
names an expression — typically a length or a counter — in `terminates
decreases <expr>` (in the contract) or `decreases <expr>` (on a loop or
function). The verifier then checks two things: that the metric strictly
decreases on every loop iteration and every recursive call, and that it is
bounded below so it cannot decrease forever. The check is structural
first (the metric expression must be smaller after the step, by the
checker's model of the body) and, when Z3 is available, confirmed by the
solver. A loop with no `decreases` annotation is a warning on its own and
an error inside a terminating contract; recursion without a metric is
always an error.

## 6. The `unsafe` escape hatch — policy

Some things cannot be checked: a call into an unverified foreign
function, a hand-rolled optimization whose invariant the verifier cannot
see, a deliberate performance shortcut. For those, Lattice provides
`unsafe { stmts }`. The policy is deliberate and strict:

- **Allowed.** `unsafe` blocks are legal syntax and may appear anywhere a
  statement may appear.
- **Counted.** Every `unsafe` block increments a diagnostic counter, and
  any function containing one is marked `unsafe_count > 0` in its proof
  file. The count is visible in `lat check` output and in `lat proof
  inspect`.
- **Loud.** A failed contract inside `unsafe` does not fail the build,
  but it is reported as a loud warning with its diagnostic code, and the
  contract's status becomes `unsafe-skipped` — never `proved`.
- **Never silencing.** `unsafe` does not silence effect errors (`E3001`)
  or type errors. It excuses verification, not checking.
- **Minimal scope.** Authors should keep `unsafe` blocks as small as
  possible and comment why the unchecked code is correct. Reviewers
  should treat every `unsafe` block as a claim that needs a human
  argument, since no machine argument exists for it.

The design prefers a loud, counted escape hatch to a silent one. A
language that pretends everything is verified is more dangerous than one
that admits where verification stops.
