"""Effect checker tests (SPEC §8): accept cases + E3001."""

from lattice.effects import effect_check_program
from lattice.parser import parse_source


def check(src: str):
    return effect_check_program(parse_source(src, "t.lat"), "t.lat")


def codes(diags):
    return [d.code for d in diags]


def errors(diags):
    return [d for d in diags if d.severity == "error"]


def test_pure_fn_ok():
    diags = check("fn f(xs: List[Int]) -> Int { return len(xs) }")
    assert errors(diags) == []


def test_io_fn_with_print_ok():
    diags = check("fn f() effects { io } { print(\"hi\") }")
    assert errors(diags) == []


def test_main_defaults_to_io():
    diags = check("fn main() { print(\"hi\") }")
    assert errors(diags) == []


def test_io_in_pure_fn_e3001():
    diags = check("fn f() { print(\"hi\") }")
    assert "E3001" in codes(errors(diags))


def test_transitive_io_e3001():
    diags = check("fn helper() effects { io } { print(\"hi\") }\n"
                  "fn f() { helper() }")
    assert "E3001" in codes(errors(diags))


def test_transitive_io_declared_ok():
    diags = check("fn helper() effects { io } { print(\"hi\") }\n"
                  "fn f() effects { io } { helper() }")
    assert errors(diags) == []


def test_push_alloc_in_pure_fn_e3001():
    diags = check("fn f(xs: List[Int]) { xs.push(1) }")
    assert "E3001" in codes(errors(diags))


def test_push_alloc_declared_ok():
    diags = check("fn f(xs: List[Int]) effects { alloc } { xs.push(1) }")
    assert errors(diags) == []


def test_std_sort_alloc_e3001():
    diags = check("use std::sort;\n"
                  "fn f(xs: List[Int]) -> List[Int] { return std::sort::sort_ints(xs) }")
    assert "E3001" in codes(errors(diags))


def test_unsafe_does_not_silence_e3001():
    diags = check("fn f() { unsafe { print(\"hi\") } }")
    assert "E3001" in codes(errors(diags))


def test_contract_effects_count_as_declared():
    diags = check("contract Loud { effects { io } }\n"
                  "fn f() contract Loud { print(\"hi\") }")
    assert errors(diags) == []


def test_unknown_callee_is_not_effect_error():
    # Unknown callees are the type checker's error (E1002), not E3001.
    diags = check("fn f() { nosuchfn() }")
    assert errors(diags) == []
