# Agent Guide — Writing Lattice Packages (v0.1.0)

> For AI agents (and humans working like them) writing Lattice code.
> Lattice is a new language under active development by SLRB Labs; this
> guide describes the v0.1.0 workflow as specified in `SPEC.md`. A
> condensed, skill-format version of this guide lives in
> `skills/lattice-package-author/SKILL.md`.

## 1. The one rule

**Write the contract before the body.** A Lattice package is a set of
contracts plus providers that satisfy them. If you catch yourself writing
a function body first and a contract afterwards, stop and reverse the
order. The contract is the specification the verifier checks; the body is
just one way to satisfy it.

## 2. Deterministic style

Agents produce better Lattice code when the style is rigid. Follow it
exactly:

- 4-space indentation. One blank line between top-level items.
- `let` for immutable bindings, `let mut` only when the value changes.
- Annotate types on every `let` at a function boundary and on every
  function parameter and return type. Let the checker infer locals only
  when the type is obvious from the right-hand side.
- No string interpolation (it does not exist): use `+` and `str(x)`.
- `if` is a statement, never an expression. Use `match` when you need a
  value.
- Sort `use` lines alphabetically. Run `lat fmt` before every check;
  formatting is idempotent, so there is no reason not to.
- One contract per function, named for what it guarantees (`Sorted`,
  `ReplaceKeepsLength`), not for the function (`SortContract`).

## 3. The contract-first workflow

1. **Name the function and its contract.** Write the `contract` block:
   `requires` (what the caller must give), `ensures` (what the function
   promises about `result`), `terminates decreases <expr>` (the metric),
   `effects { ... }` (the budget).
2. **Declare the function** with the contract clause:
   `fn name(p: T) -> Ret contract Name { ... }`. If it does I/O, add
   `effects { io }` (or `net`); otherwise leave it pure.
3. **Write the body** to satisfy the contract, not to satisfy a test.
4. **Run `lat check`.** Fix every diagnostic. A failed contract is a
   failed build (exit code 1) — do not work around it, do not delete the
   contract to make it pass, and do not wrap the body in `unsafe` to
   silence it.
5. **Run `lat proof update`** once `lat check` is green, then
   `lat proof check` to confirm the certificate re-verifies.
6. **Run `lat test`** before declaring the package done.

## 4. The check / proof loop

```sh
lat fmt src/main.lat
lat check src/main.lat
# fix diagnostics; repeat until exit 0
lat proof update src/main.lat
lat proof check src/main.lat
lat test
```

Loop on `lat check` output, one diagnostic at a time. Common codes:
`E1001` type errors, `E2001` use-after-move, `E2002` conflicting
borrows, `E3001` effect violations. A contract verdict of `unknown`
means the verifier could not decide — simplify the contract or the body
until it becomes `proved`; do not ship a package whose contracts are
mostly `unknown`.

## 5. Ownership and effects — the two mistakes agents make most

**Moves.** `List`, `Map`, `Str`, and struct values move on assignment
and on being passed to a function. If you need the value afterwards,
borrow it (`&xs`) and take a `&List[Int]` parameter, or build a new
value instead of reusing the old one. Scalars (`Int`, `Bool`, `UInt64`)
copy and never move.

```lat
fn total(xs: &List[Int]) -> Int {
  let mut sum: Int = 0
  for i in 0..len(xs) {
    sum = sum + xs[i]
  }
  return sum
}
```

**Effects.** `print` is `io`, network is `net`, `push` is `alloc`. A
function that prints must declare `effects { io }` (or claim a contract
whose effects include `io`). A pure function that calls `print` is an
error, and `unsafe` does not excuse it. When a helper needs an effect
its caller lacks, either give the caller the effect or restructure so
the effect happens at the boundary (for example, compute a `Str` purely
and print it in `main`).

## 6. Error handling

Use the types, not panics:

- A lookup that may miss returns `Option[T]` (`Some(x)` / `None`).
- A conversion or operation that may fail returns `Result[T, E]`
  (`Ok(x)` / `Err(e)`).
- Handle both with `match`. Do not use `assert` as error handling —
  `assert(cond, msg)` aborts at runtime and is for invariants, not for
  expected failures.

```lat
fn describe(r: Result[UInt64, Str]) -> Str {
  return match r {
    Ok(v) => "ok: " + str(v),
    Err(e) => "error: " + e
  }
}
```

## 7. When `unsafe` is (and is not) acceptable

Acceptable: a foreign call or hand-optimized routine whose invariant the
verifier genuinely cannot see, kept in the smallest possible `unsafe`
block, with a comment explaining why the unchecked code is correct.

Not acceptable: silencing a failed contract, hiding an effect violation
(it will not work — `unsafe` never silences effect errors), or wrapping
a whole function because the contract was hard to satisfy. If a contract
fails, fix the body or fix the contract — a contract that is wrong is a
bug in the specification, and changing it deliberately, with a reason,
is legitimate; deleting it to get green is not.

## 8. Common errors

| Symptom | Likely cause | Fix |
| ------- | ------------ | --- |
| `E1001` type mismatch | Wrong type, or `&` / `&mut` misuse | Annotate and match the declared types exactly. |
| `E2001` use-after-move | Using a moved `List`/`Map`/`Str`/struct | Borrow (`&`) or restructure to build a new value. |
| `E2002` conflicting borrows | Live `&mut` plus another borrow | End one borrow before starting the other. |
| `E3001` effect violation | `print`/net in a pure function | Declare the effect or move the effect to the boundary. |
| Contract `failed` | Body does not satisfy `ensures` | Fix the body; if the contract is wrong, correct it explicitly. |
| Contract `unknown` | Verifier cannot decide | Simplify the contract/body; avoid cleverness the interval checker cannot follow. |
| `while` warning | Missing `decreases` | Add `decreases <expr>`; required inside terminating contracts. |
| `lat proof check` fails | Source edited after `proof update` | Re-run `lat proof update`, then `lat proof check`. |
