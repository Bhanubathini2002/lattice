"""Parser tests: every statement/expression form in SPEC §4-6 parses,
and syntax errors carry an exact line/col."""

import pytest

from lattice.lexer import LatticeError
from lattice.parser import parse_source


def parse(src):
    return parse_source(src, "t.lat")


def test_use_sorted_path():
    prog = parse("use std::sort;")
    assert prog.items[0].path == "std::sort"


def test_contract_clauses():
    prog = parse(
        "contract Sorted {\n"
        "  requires len(xs) >= 0\n"
        "  ensures len(result) == len(xs)\n"
        "  terminates decreases len(xs)\n"
        "  effects { read, alloc }\n"
        "}\n")
    c = prog.items[0]
    assert c.name == "Sorted"
    assert c.requires is not None and c.ensures is not None
    assert c.terminates is not None
    assert c.effects == ["read", "alloc"]


def test_fn_header_effects_and_contract():
    prog = parse("fn sort(xs: List[Int]) -> List[Int] effects { io } contract Sorted { return xs }")
    fn = prog.items[0]
    assert fn.name == "sort"
    assert fn.params[0].name == "xs" and fn.params[0].type == "List[Int]"
    assert fn.ret_type == "List[Int]"
    assert fn.effects == ["io"]
    assert fn.contract_name == "Sorted"


def test_fn_no_return_type():
    prog = parse("fn main() effects { io } { print(\"hi\") }")
    assert prog.items[0].ret_type is None


def test_pub_fn():
    prog = parse("pub fn f() { return }")
    assert prog.items[0].is_pub is True


def test_struct_and_enum():
    prog = parse("struct Point { x: Int, y: Int }\nenum Shape { Circle(Int), Rect(Int, Int) }")
    assert prog.items[0].fields == [("x", "Int"), ("y", "Int")]
    assert prog.items[1].variants == [("Circle", ["Int"]), ("Rect", ["Int", "Int"])]


def test_impl_of_contract():
    prog = parse("impl FastSort of Sorted { fn sort(xs: List[Int]) -> List[Int] { return xs } }")
    impl = prog.items[0]
    assert impl.name == "FastSort" and impl.contract_name == "Sorted"
    assert impl.methods[0].name == "sort"


def test_let_and_assign_and_augassign():
    prog = parse("fn f() { let x: Int = 1\n let mut y = 2\n y = y + 1\n y += 1\n y -= 2 }")
    body = prog.items[0].body
    assert body[0].name == "x" and body[0].type == "Int"
    assert body[1].mutable is True
    assert body[2].op == "=" and body[3].op == "+=" and body[4].op == "-="


def test_if_else_and_while_decreases():
    prog = parse("fn f(x: Int) { if x > 0 { return 1 } else { return 0 }\n"
                 "while x > 0 decreases x { x = x - 1 } }")
    body = prog.items[0].body
    assert body[0].else_body
    assert body[1].decreases is not None


def test_for_range_and_for_in_list():
    prog = parse("fn f(xs: List[Int]) { for i in 0..10 { print(i) }\n for v in xs { print(v) } }")
    body = prog.items[0].body
    assert body[0].var == "i" and body[0].iterable.op == ".."
    assert body[1].var == "v"


def test_match_statement_arms():
    prog = parse("fn f(v: Option[Int]) { match v { Some(x) => print(x), None => print(0), _ => print(9) } }")
    m = prog.items[0].body[0]
    assert [a.pattern for a in m.arms] == ["Some(x)", "None", "_"]
    assert m.arms[0].bindings == ["x"]


def test_match_expression():
    prog = parse("fn f(v: Option[Int]) -> Int { let y = match v { Some(x) => x, None => 0 } return y }")
    let = prog.items[0].body[0]
    assert let.value.__class__.__name__ == "MatchExpr"


def test_expressions_all_forms():
    src = (
        "fn f() {\n"
        "  let a = [1, 2, 3]\n"
        "  let m = {\"k\": 1}\n"
        "  let s = Point { x: 1, y: 2 }\n"
        "  let e = Shape::Circle(3)\n"
        "  let o = Some(1)\n"
        "  let n = None\n"
        "  let ok = Ok(1)\n"
        "  let er = Err(\"bad\")\n"
        "  let v = a[0] + len(a) * 2\n"
        "  let b = !true && false || true\n"
        "  let c = a.push(4)\n"
        "  let d = s.x\n"
        "  let e2 = -5\n"
        "}\n")
    prog = parse(src)
    assert len(prog.items[0].body) == 13


def test_unsafe_block():
    prog = parse("fn f() { unsafe { print(1) } }")
    assert prog.items[0].body[0].__class__.__name__ == "UnsafeBlock"


def test_syntax_error_line_col():
    with pytest.raises(LatticeError) as exc:
        parse("fn f() {\n  let x = \n}\n")
    assert exc.value.line == 3  # error surfaces at the closing brace line
    assert exc.value.code == "E1005"


def test_unterminated_block_error():
    with pytest.raises(LatticeError):
        parse("fn f() { let x = 1")


def test_fn_decreases_annotation():
    prog = parse("fn f(n: Int) decreases n { return n }")
    assert prog.items[0].decreases is not None


def test_return_match_expression():
    # Regression (Phase 4): `return match ...` must parse the match as
    # the return value (SPEC §6: match is an expression), not as a bare
    # return followed by a stray match statement.
    prog = parse(
        "fn f(x: Option[Int]) -> Int {\n"
        "  return match x {\n"
        "    Some(v) => v,\n"
        "    None => 0\n"
        "  }\n"
        "}\n")
    ret = prog.items[0].body[0]
    assert ret.__class__.__name__ == "Return"
    assert ret.value is not None
    assert ret.value.__class__.__name__ == "MatchExpr"
