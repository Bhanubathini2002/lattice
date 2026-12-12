"""Formatter tests: canonical output, idempotence, and the precedence
parenthesization regression (fmt must never change what code means)."""

from dataclasses import fields, is_dataclass
from pathlib import Path

from lattice import formatter
from lattice.formatter import format_source
from lattice.parser import _PRECEDENCE, parse_source

HELLO = 'fn main() effects { io } {\n    print("Hello, Lattice!")\n}\n'

MESSY = (
    "use std::sort;\nuse std::map;\n"
    "fn   main( ) effects{io}{print( \"Hello, Lattice!\" )}\n"
    "struct Point{x:Int,y:Int}\n"
)


def test_hello_world_already_canonical():
    assert format_source(HELLO) == HELLO


def test_formatter_idempotent_hello():
    once = format_source(HELLO)
    assert format_source(once) == once


def test_formatter_idempotent_messy():
    once = format_source(MESSY)
    assert format_source(once) == once


def test_messy_formatting_details():
    out = format_source(MESSY)
    # use lines sorted
    assert out.index("use std::map;") < out.index("use std::sort;")
    # one blank line between top-level items
    assert "\n\n" in out
    # 4-space indent inside fn
    assert '    print("Hello, Lattice!")' in out
    # spaces around binary ops / struct fields normalized
    assert "struct Point { x: Int, y: Int }" in out
    # trailing newline
    assert out.endswith("\n") and not out.endswith("\n\n")


def test_formatter_spaces_around_binary_ops():
    out = format_source("fn f() { let x = 1+2*3 }")
    assert "1 + 2 * 3" in out


def test_formatter_example_file_idempotent():
    path = Path(__file__).resolve().parent.parent / "examples" / "hello-world" / "main.lat"
    src = path.read_text()
    assert format_source(src, str(path)) == src
    assert format_source(format_source(src, str(path)), str(path)) == src


# ---------------------------------------------------------------------------
# Precedence parenthesization regression.
#
# The formatter used to print every sub-expression bare, dropping
# parentheses and changing meaning on re-parse: `result == (a && b)`
# became `result == a && b` (i.e. `(result == a) && b`) and `!(x == y)`
# became `!x == y`. That turned proved Forge Five contracts into failed
# or ill-typed ones. fmt must preserve the AST (modulo spans) and stay
# idempotent for every precedence/associativity combination.
# ---------------------------------------------------------------------------

def _strip_spans(node):
    if is_dataclass(node):
        return (type(node).__name__, tuple(
            (f.name, _strip_spans(getattr(node, f.name)))
            for f in fields(node) if f.name != "span"))
    if isinstance(node, (list, tuple)):
        return tuple(_strip_spans(item) for item in node)
    return node


def _assert_round_trip(source: str) -> str:
    once = format_source(source)
    assert format_source(once) == once, f"not idempotent: {source!r} -> {once!r}"
    assert _strip_spans(parse_source(source)) == _strip_spans(parse_source(once)), \
        f"fmt changed the AST: {source!r} -> {once!r}"
    return once


def test_formatter_precedence_table_matches_parser():
    # The formatter's copy of the precedence table must not drift from
    # the parser's, or parenthesization silently becomes wrong again.
    assert formatter._BINOP_PRECEDENCE == _PRECEDENCE


def test_formatter_keeps_meaning_bearing_parentheses():
    cases = {
        "contract C { ensures result == (a && b) }":
            "ensures result == (a && b)",
        "contract C { ensures !(x == y) }":
            "ensures !(x == y)",
        "fn f() { let x = (a + b) * c }": "let x = (a + b) * c",
        "fn f() { let x = (a || b) && c }": "let x = (a || b) && c",
        "fn f() { let x = a - (b - c) }": "let x = a - (b - c)",
        "fn f() { let x = a - (b + c) }": "let x = a - (b + c)",
        "fn f() { let x = a == (b == c) }": "let x = a == (b == c)",
        "fn f() { let x = -(a + b) }": "let x = -(a + b)",
        "fn f() { let x = &mut (a + b) }": "let x = &mut (a + b)",
        "fn f() { let x = (a + b).field }": "let x = (a + b).field",
        "fn f() { let x = (-a).field }": "let x = (-a).field",
        "fn f() { let x = (a * b) .. c }": "let x = (a * b) .. c",
        "fn f() { let x = a .. (b .. c) }": "let x = a .. (b .. c)",
    }
    for source, expected in cases.items():
        assert expected in _assert_round_trip(source)


def test_formatter_drops_only_redundant_parentheses():
    cases = {
        "fn f() { let x = a + b * c }": "let x = a + b * c",
        "fn f() { let x = (a * b) + c }": "let x = a * b + c",
        # Equal precedence on the left re-parses identically (left assoc).
        "fn f() { let x = (a - b) - c }": "let x = a - b - c",
        "fn f() { let x = (a == b) == c }": "let x = a == b == c",
        "fn f() { let x = (a && b) && c }": "let x = a && b && c",
    }
    for source, expected in cases.items():
        assert expected in _assert_round_trip(source)


def test_formatter_all_binary_operator_pairs_round_trip():
    for inner in _PRECEDENCE:
        for outer in _PRECEDENCE:
            _assert_round_trip(f"fn f() {{ let x = (a {inner} b) {outer} c }}")
            _assert_round_trip(f"fn f() {{ let x = a {outer} (b {inner} c) }}")
            _assert_round_trip(
                f"fn f() {{ let x = ((a {inner} b) {outer} c) {inner} d }}")


def test_formatter_unary_and_postfix_operands_round_trip():
    for op in _PRECEDENCE:
        _assert_round_trip(f"fn f() {{ let x = !(a {op} b) }}")
        _assert_round_trip(f"fn f() {{ let x = -(a {op} b) }}")
        _assert_round_trip(f"fn f() {{ let x = &(a {op} b) }}")
        _assert_round_trip(f"fn f() {{ let x = &mut (a {op} b) }}")
        _assert_round_trip(f"fn f() {{ let x = (a {op} b).field }}")
        _assert_round_trip(f"fn f() {{ let x = (a {op} b).method(c) }}")
        _assert_round_trip(f"fn f() {{ let x = (a {op} b)[c] }}")
    for source in (
        "fn f() { let x = (-a).field }",
        "fn f() { let x = (!a)[i] }",
        "fn f() { let x = (&a).field }",
        "fn f() { let x = (&mut a).field }",
        # "&" + "&a" must not lex back as the "&&" operator.
        "fn f() { let x = & &a }",
        "fn f() { let x = & &mut a }",
        "fn f() { let x = - -a }",
        "fn f() { let x = !!a }",
        "fn f() { let x = a + -b }",
        "fn f() { let x = a - -b }",
        "fn f() { let x = a && !b }",
        "fn f() { let x = f(a + b, (c || d) && e) }",
    ):
        _assert_round_trip(source)


# Contract clauses copied from the Forge Five lattice-contracts
# (slrb-labs/sectors/lattice-contracts/*.lat), whose proved contracts
# the old formatter mangled. Embedded so this repo stays self-contained.
_FORGE_CONTRACTS = (
    # tenant_isolation.lat
    "contract TenantVisibleById {"
    " requires row_tenant >= 0 && tenant >= 0"
    " ensures result == (is_admin || row_tenant == tenant)"
    " && (is_admin || row_tenant == tenant || !result) }",
    "contract CrossTenantIs404 {"
    " ensures (!is_admin && !(row_tenant == tenant) && result == 404)"
    " || ((is_admin || row_tenant == tenant) && result == 200) }",
    # idempotency.lat
    "contract IdempotencyDecision {"
    " ensures (result == 1) == (seen && same_hash && !expired && !in_progress)"
    " && (result == 2) == (seen && !same_hash && !expired && !in_progress)"
    " && (result == 3) == (seen && !expired && in_progress)"
    " && (result == 0) == (!seen || expired)"
    " && result >= 0 && result <= 3 }",
    "contract ReplayDoesNotReexecute {"
    " ensures (decision == 0 && result == count + 1)"
    " || (decision != 0 && result == count) }",
    # ledger_double_entry.lat
    "contract AcceptTotals {"
    " ensures result == (n_postings >= 2 && n_postings <= 100"
    " && debits == credits && debits > 0) }",
    "contract BalancedNetZero {"
    " ensures result == debits - credits"
    " && (!(debits == credits) || result == 0) }",
    # quota_enforcement.lat
    "contract QuotaReserve {"
    " ensures (result == used + amount || result == used)"
    " && (exempt || result <= quota || (used > quota && result == used))"
    " && result >= used }",
    "contract QuotaAdmit {"
    " ensures result == (exempt || used + amount <= quota)"
    " && (exempt || used + amount <= quota || !result) }",
    # webhook_signing.lat
    "contract TimestampFresh {"
    " ensures result == (now - timestamp <= tolerance"
    " && timestamp - now <= tolerance) }",
)


def test_formatter_forge_contract_clauses_round_trip():
    for source in _FORGE_CONTRACTS:
        _assert_round_trip(source)
