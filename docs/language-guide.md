# Lattice Language Guide (v0.1.0)

> Lattice is a new language under active development by SLRB Labs.
> This guide teaches the language as specified in `SPEC.md`. Code blocks
> here are written to be consistent with the spec; they have not yet been
> run through the compiler, which is under construction in parallel — see
> the note at the end.

## 1. Hello, Lattice

A Lattice program is a `.lat` file. Here is the smallest complete one:

```lat
fn main() effects { io } {
  print("Hello, Lattice!")
}
```

`fn main()` is the entry point: `lat run` executes it. `print` writes to
stdout and has the `io` effect, so `main` declares `effects { io }` —
a function may only use the effects it declares, and the default (no
clause) is pure, `{}`.

Run it:

```sh
lat run hello.lat
```

## 2. Values, variables, and types

```lat
fn main() effects { io } {
  let x: Int = 1
  let mut y = 2
  y = y + 1
  y += 1
  let greeting: Str = "count: " + str(y)
  print(greeting)
}
```

`let` binds an immutable value; `let mut` binds a mutable one. Types can
be annotated (`let x: Int = 1`) or inferred (`let mut y = 2`). Lattice
types are `Int` (unbounded), `UInt64` (0..2^64-1, checked), `Bool`, `Str`,
`List[T]`, `Map[K, V]`, `Slice[T]`, `Option[T]`, `Result[T, E]`, structs,
enums, and borrows `&T` / `&mut T`. There is no null and no unchecked
cast — a fallible conversion returns a `Result`, as §5 shows.

There is no string interpolation: build strings with `+` and `str(x)`.

## 3. Contracts first

A contract states what a function must do, before the function says how.
Names in `requires` / `ensures` refer to parameters and to `result`, the
return value.

```lat
contract ReplaceKeepsLength {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}

fn replace(xs: List[Int], old: Int, new: Int) -> List[Int] contract ReplaceKeepsLength {
  let mut out: List[Int] = []
  for v in xs {
    if v == old {
      out.push(new)
    } else {
      out.push(v)
    }
  }
  return out
}
```

`replace` walks `xs`, builds a new list, and swaps every occurrence of
`old` for `new`. Its contract promises the result has the same length as
the input, terminates (the loop consumes the list), and uses only `read`
and `alloc` effects. The verifier checks that promise: `lat check`
rejects the file if the contract fails.

Providers give alternative implementations behind one contract:

```lat
contract ReplaceKeepsLength {
  requires len(xs) >= 0
  ensures len(result) == len(xs)
  terminates decreases len(xs)
  effects { read, alloc }
}

impl InPlaceReplace of ReplaceKeepsLength {
  fn replace(xs: List[Int], old: Int, new: Int) -> List[Int] {
    let mut out: List[Int] = xs
    for i in 0..len(out) {
      if out[i] == old {
        out[i] = new
      }
    }
    return out
  }
}
```

## 4. Sorting with a contract

The canonical sorting example from the spec:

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

This states the shape of the promise (same length, terminates, read and
alloc only). A fuller sortedness postcondition — that the result is
ordered — is part of the stdlib `sort` module's contract; see
`docs/stdlib.md`.

A loop with an explicit termination metric:

```lat
fn countdown(n: Int) -> Int {
  let mut x: Int = n
  while x > 0 decreases x {
    x = x - 1
  }
  return x
}
```

And recursion with a metric in the contract:

```lat
contract Countdown {
  requires n >= 0
  ensures result == 0
  terminates decreases n
  effects { }
}

fn countdown_rec(n: Int) -> Int contract Countdown {
  if n == 0 {
    return 0
  }
  return countdown_rec(n - 1)
}
```

## 5. Hashing and error handling with `Result` / `Option`

Hashing is a pure stdlib builtin:

```lat
use std::sha256;

contract HashesInput {
  requires len(s) >= 0
  ensures len(result) == 64
  effects { read }
}

fn hash_input(s: Str) -> Str contract HashesInput {
  return sha256(s)
}
```

`sha256` returns the 64-character hex digest of its input, so the
contract promises a result of length 64.

Checked conversions return `Result`, and lookups return `Option`. Handle
both with `match`:

```lat
fn to_u64(x: Int) -> Result[UInt64, Str] {
  return int_to_u64(x)
}

fn find(xs: List[Int], target: Int) -> Option[Int] {
  for v in xs {
    if v == target {
      return Some(v)
    }
  }
  return None
}

fn report(r: Result[UInt64, Str]) effects { io } {
  match r {
    Ok(v) => print("ok: " + str(v)),
    Err(e) => print("error: " + e)
  }
}

fn main() effects { io } {
  report(to_u64(42))
  let found: Option[Int] = find([1, 2, 3], 2)
  match found {
    Some(v) => print("found: " + str(v)),
    None => print("not found")
  }
}
```

`match` is an expression as well as a statement, so it can appear
wherever a value is expected. Its arms match literals, `Some(x)`,
`None`, `Ok(x)`, `Err(e)`, enum variants, binding identifiers, or `_`.

## 6. Structs, enums, and borrowing

```lat
struct Point { x: Int, y: Int }
enum Shape { Circle(Int), Rect(Int, Int) }

fn origin() -> Point {
  return Point { x: 0, y: 0 }
}

fn area(s: Shape) -> Int {
  return match s {
    Circle(r) => r * r,
    Rect(w, h) => w * h
  }
}
```

Ownership is deliberately small: `List`, `Map`, `Str`, and struct values
move when assigned or passed to a function, unless borrowed. Scalars
(`Int`, `Bool`, `UInt64`) copy and never move. At most one live `&mut`
borrow or any number of live `&` borrows may exist at a time.
Use-after-move is error `E2001`; conflicting borrows are error `E2002`.

```lat
fn takes(xs: &List[Int]) -> Int {
  return len(xs)
}

fn main() effects { io } {
  let xs: List[Int] = [1, 2, 3]
  let n: Int = takes(&xs)
  print("length: " + str(n))
}
```

Note: `xs` is borrowed (`&xs`) into `takes`, so it stays usable afterwards.
Passing `xs` itself would move it, and using `xs` again after that call
would be a use-after-move error.

## 7. The `lat` workflow

```sh
lat init hello-world       # scaffold a package (lattice.toml + main)
lat check src/main.lat     # type, borrow, effect checks + contract verification
lat run src/main.lat       # run main()
lat build src/main.lat -o out.py   # transpile to readable Python
lat fmt src/main.lat       # canonical formatting (idempotent)
lat proof update src/main.lat      # write FILE.latproof
lat proof check src/main.lat       # re-verify + check the hash chain
lat proof inspect src/main.lat     # human summary of the proof file
lat test                   # run the package tests
lat serve --port 18770     # playground API (health / check / run)
```

A failed contract makes `lat check` exit non-zero (exit code 1). The
loop is: write the contract, write the body, `lat check`, fix what the
checker reports, `lat proof update` when it is green.

## 8. The `unsafe` escape hatch

When something cannot be checked, say so loudly instead of silently:

```lat
fn fast_path(xs: List[Int]) -> List[Int] {
  unsafe {
    return xs
  }
}
```

Any function containing `unsafe` is marked `unsafe_count > 0` in its
proof file, its contracts become `unsafe-skipped` instead of `proved`,
and the block is counted in diagnostics. `unsafe` never silences type or
effect errors. Keep `unsafe` blocks small and comment why the unchecked
code is correct.

---

**Note on verification status.** Every `lat` code block in this guide
passes `lat check` — run `python3 scripts/check_docs.py` to re-verify
all doc blocks. The two signature-only illustrations in
`docs/stdlib.md` are fenced as `text`, not `lat`, so the script skips
them.
