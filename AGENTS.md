# AGENTS.md — Lattice

Guidance for AI agents (and humans) working in this repository.

## What this is

Lattice is a contract-first programming language for agent-written
software, by SLRB Labs. v0.1.0 is under active development. The binding
spec is `SPEC.md` — read it before changing anything about the language.

## Rules

- **Spec first.** Language changes start in `SPEC.md`. The implementation
  follows the spec; never the other way around.
- **Original work only.** Do not copy code, text, or assets from any other
  project (including Truss / finiteloop/truss). See `ip/originality.md`.
  Lattice was designed spec-first and stays that way.
- **No invented claims.** No fake benchmarks, users, or performance
  numbers. State only what is true and measured.
- **Contracts are real.** Checkers are not stubs. A failed contract fails
  `lat check`. Do not weaken a contract or wrap code in `unsafe` to get
  green; fix the body or correct the contract explicitly, with a reason.
- **Tests before done.** Run `~/workspace/lattice/.venv/bin/pytest -q`
  (or the repo venv's pytest). All green before a phase is claimed done.
- **Deterministic style.** 4-space indent, `lat fmt` before every check,
  sorted `use` lines.
- **Stop-before-submit applies to the product, not this repo.** Nothing
  here is submitted anywhere; but do not push to GitHub — the coordinator
  pushes.

## Layout

- `SPEC.md` — binding specification.
- `ip/` — IP pack: design, language spec, contract/proof design,
  architecture, originality.
- `docs/` — public user documentation.
- `skills/lattice-package-author/` — agent skill for writing Lattice.
- `site/` — static landing page (self-contained, no CDN).
- `src/lattice/` — Python implementation (compiler workstream).
- `stdlib/` — one `.lat` file + `.latproof` per module.
- `tests/` — pytest, mirroring the compiler stages.

## Workflow

```sh
lat fmt FILE...
lat check FILE...
lat proof update FILE...
lat proof check FILE...
lat test
```

See `docs/agent-guide.md` and `skills/lattice-package-author/SKILL.md`
for the full agent workflow.
