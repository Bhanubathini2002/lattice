# Contributing to Lattice

Lattice is a new programming language by SLRB Labs, released under the
Apache License, Version 2.0. Contributions are welcome under the same
license.

## How to contribute

1. Read `SPEC.md` (the binding specification) and `ip/design.md` (the
   design rationale). Language changes start in the spec.
2. Open an issue describing what you want to change and why, before
   writing code.
3. Fork the repository, create a branch, and make your change.
4. Run the checks (see below) and make sure everything is green.
5. Open a pull request against `main`, describing the change, the spec
   section it touches, and the test results.

## Checks

```sh
# from the repo root, with the virtualenv active
pytest -q
lat fmt src/ tests/ stdlib/
lat check stdlib/ tests/
lat proof check stdlib/
```

All tests must pass before a change is claimed done. The formatter is
idempotent (`fmt(fmt(x)) == fmt(x)`); if formatting changes a file,
commit the formatted version.

## Originality

All contributions must be original work. Do not copy code, text, or
assets from any other project — including Truss (`finiteloop/truss`) or
any other language implementation. Lattice was designed spec-first, and
it stays that way; see `ip/originality.md`. Anything that looks copied
from another project will be rejected until its provenance is
established. By contributing, you agree that your contribution is your
own original work and is licensed under the Apache License, Version 2.0.

## Honesty

Do not add benchmarks, user counts, or performance claims that have not
been measured. Do not weaken a contract or wrap code in `unsafe` to make
a failing check pass; fix the body, or correct the contract explicitly
with a stated reason. A contract verdict of `unknown` is a signal to
simplify, not something to hide.

## Style

- Python code: 4-space indent, type annotations on public functions.
- Lattice code: 4-space indent, one blank line between top-level items,
  `lat fmt` canonical output, sorted `use` lines.
- Contracts before bodies; one contract per function, named for what it
  guarantees.
- Commit messages: short imperative summary, with the spec section or
  issue number where relevant.
