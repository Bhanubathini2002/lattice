# Lattice

**A contract-first programming language for agent-written software — by SLRB Labs.**

Lattice is a new language (v0.1.0, under active development). Instead of
asking an agent to write code and hoping tests catch mistakes, Lattice
asks the author — human or agent — to write down what the code must do
*first*, as a machine-checked contract, and then to write an
implementation the compiler verifies against that contract. Contracts,
providers, and machine-checked proofs; spend tokens once at authoring
time for software that stays correct.

- **Live site:** https://lattice.187-4-213-4.sslip.io/ (live since Dec 7 2026)
- **Author:** Bhanu Prakash Bathini (Bbathini57@gmail.com), SLRB Labs
- **License:** Apache-2.0 — see [LICENSE](LICENSE)
- **Docs:** [Language Guide](docs/language-guide.md) · [Compiler Design](docs/compiler-design.md) · [Stdlib](docs/stdlib.md) · [Agent Guide](docs/agent-guide.md)
- **IP pack:** [ip/README.md](ip/README.md) — design, language spec, contract/proof design, architecture, originality
- **Agent skill:** [skills/lattice-package-author/SKILL.md](skills/lattice-package-author/SKILL.md)
- **Brand:** SLRB Labs dark — background `#08080A`, surface `#101114`, text `#F5F6F7`. The SLRB Labs mark is the mark of SLRB Labs, used with permission of SLRB Labs.

## Quick example

Hello, world:

```lat
fn main() effects { io } {
  print("Hello, Lattice!")
}
```

A contracted function — the promise comes before the body:

```lat
contract Sorted {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}

fn sort(xs: List[Int]) -> List[Int] contract Sorted {
  let mut out: List[Int] = xs
  return out
}
```

`lat check` verifies the contract. A failed contract fails the build;
a proof is recorded in a hash-chained `.latproof` certificate.

## Lattice vs. traditional languages

| Feature | Traditional languages | Lattice |
| ------- | --------------------- | ------- |
| Contracts | Comments or assertions, if any | First-class: `requires` / `ensures` / `terminates` / `effects`, checked by the compiler |
| Proofs | None | Machine-checked verdicts (`proved` / `failed` / `unknown` / `unsafe-skipped`) in `.latproof` certificates |
| Effects | Invisible | Declared and enforced transitively: `read`, `write`, `io`, `net`, `alloc` |
| Ownership | Manual or GC, unchecked aliasing | Ownership-lite: move by default, `&` / `&mut` borrows, use-after-move is an error |
| Implementations | One function, one body | Providers: `impl ... of ...` swaps implementations behind one contract |
| Determinism | Formatter and runtime vary | Idempotent formatter, tree-walking interpreter, re-checkable proofs |

## Install

```sh
git clone https://github.com/Bhanubathini2002/lattice.git
cd lattice
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
lat --version
```

## CLI

| Command | Meaning |
| ------- | ------- |
| `lat --version` | Print the Lattice version. |
| `lat init NAME` | Create a new package named `NAME`. |
| `lat check FILE...` | Type, borrow, and effect checks + contract verification. |
| `lat run FILE [args]` | Run a file's `main` function. |
| `lat build FILE -o OUT.py` | Transpile to readable Python. |
| `lat test [DIR]` | Run the package's tests. |
| `lat fmt FILE...` | Canonical formatting (idempotent). |
| `lat doc FILE...` | Generate documentation. |
| `lat proof update \| check \| inspect FILE...` | Manage `.latproof` proof certificates. |
| `lat serve [--port 18770]` | Playground API server (default port 18770). |

## Standard library

`map`, `sort`, `sha256`, `json`, `http`, `crc32`, `bytebuffer`, `slice`,
`str` — one `.lat` file per module under `stdlib/`, each with a contract,
a provider, and a proof file. All nine are implemented (Phase 4):
`sort`'s `Sorted` contract is proved; the rest are `unknown` (the
verifier cannot yet model `Str` lengths, `Map` operations, or struct
fields). See [docs/stdlib.md](docs/stdlib.md) for the honest
per-module status, including what is not in v0.1.0 (returning map
`put`, `Err`-returning JSON parse, a network HTTP client).

## Status

Lattice v0.1.0 is under active development (2026-12-07). The
specification, documentation, IP pack, site, compiler, and stdlib are
implemented as written in Phase 4; the verifier leaves most contracts
`unknown` (see [docs/stdlib.md](docs/stdlib.md)). No benchmarks, users,
or performance numbers are claimed — none exist yet.
