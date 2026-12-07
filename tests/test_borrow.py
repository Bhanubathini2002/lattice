"""Borrow checker tests (SPEC §8): accept cases + E2001/E2002."""

from lattice.borrow import borrow_check_program
from lattice.parser import parse_source


def check(src: str):
    return borrow_check_program(parse_source(src, "t.lat"), "t.lat")


def codes(diags):
    return [d.code for d in diags]


def errors(diags):
    return [d for d in diags if d.severity == "error"]


def test_copy_values_reused_freely():
    diags = check("fn f() { let x = 1\n let y = x + 1\n let z = x + y\n print(z) }")
    assert errors(diags) == []


def test_move_then_no_use_ok():
    diags = check("fn f(xs: List[Int]) { let y = xs\n print(len(y)) }")
    assert errors(diags) == []


def test_shared_borrows_ok():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  let a = &xs\n"
                  "  let b = &xs\n"
                  "  print(a)\n"
                  "  print(b)\n}")
    assert errors(diags) == []


def test_reborrow_through_let_ok():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  let a = &xs\n"
                  "  let b = a\n"
                  "  print(b)\n}")
    assert errors(diags) == []


def test_push_does_not_move_receiver():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  xs.push(4)\n"
                  "  print(xs)\n}")
    assert errors(diags) == []


def test_use_after_move_e2001():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  let y = xs\n"
                  "  print(xs)\n}")
    assert "E2001" in codes(errors(diags))


def test_use_after_move_via_call_e2001():
    diags = check("fn take(xs: List[Int]) -> Int { return len(xs) }\n"
                  "fn f(xs: List[Int]) {\n"
                  "  let n = take(xs)\n"
                  "  print(xs)\n}")
    assert "E2001" in codes(errors(diags))


def test_mut_plus_shared_conflict_e2002():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  let a = &mut xs\n"
                  "  let b = &xs\n"
                  "  print(a)\n"
                  "  print(b)\n}")
    assert "E2002" in codes(errors(diags))


def test_double_mut_borrow_e2002():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  let a = &mut xs\n"
                  "  let b = &mut xs\n"
                  "  print(a)\n"
                  "  print(b)\n}")
    assert "E2002" in codes(errors(diags))


def test_move_while_borrowed_e2002():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  let r = &xs\n"
                  "  let y = xs\n"
                  "  print(r)\n}")
    assert "E2002" in codes(errors(diags))


def test_use_while_mut_borrow_live_e2002():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  let r = &mut xs\n"
                  "  print(xs)\n"
                  "  print(r)\n}")
    assert "E2002" in codes(errors(diags))


def test_assign_while_borrowed_e2002():
    diags = check("fn f(xs: List[Int]) {\n"
                  "  let r = &xs\n"
                  "  xs = [9]\n"
                  "  print(r)\n}")
    assert "E2002" in codes(errors(diags))
