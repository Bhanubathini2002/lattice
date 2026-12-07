"""Type checker tests (SPEC §8): accept cases + every E100x code."""

from lattice.checker import check_program
from lattice.parser import parse_source


def check(src: str):
    return check_program(parse_source(src, "t.lat"), "t.lat")


def codes(diags):
    return [d.code for d in diags]


def errors(diags):
    return [d for d in diags if d.severity == "error"]


VALID = """
struct Point { x: Int, y: Int }
enum Shape { Circle(Int), Rect(Int, Int) }
fn area(s: Shape) -> Int {
    let v = match s { Circle(r) => r, Rect(w, h) => w * h, _ => 0 }
    return v
}
fn main() effects { io } {
    let p = Point { x: 1, y: 2 }
    let s = Shape::Circle(3)
    let xs = [1, 2, 3]
    let n = len(xs)
    print(p.x + n)
    print(area(s))
}
"""


def test_valid_program_passes():
    assert errors(check(VALID)) == []


def test_let_inference_no_annotation():
    diags = check("fn f() { let x = 1\n let y = x + 2\n let s = \"hi\"\n let b = true }")
    assert errors(diags) == []


def test_let_inference_option_none():
    diags = check(
        "fn f() -> Int {\n"
        "  let o: Option[Int] = None\n"
        "  let v = match o { Some(x) => x, None => 0 }\n"
        "  return v\n}")
    assert errors(diags) == []


def test_type_mismatch_e1001():
    diags = check("fn f() { let x: Int = \"hi\" }")
    assert "E1001" in codes(errors(diags))


def test_unknown_name_e1002():
    diags = check("fn f() { let x = nope + 1 }")
    assert "E1002" in codes(errors(diags))


def test_unknown_function_e1002():
    diags = check("fn f() { nosuchfn(1) }")
    assert "E1002" in codes(errors(diags))


def test_arity_e1003():
    diags = check("fn g(a: Int, b: Int) -> Int { return a + b }\n"
                  "fn f() { let x = g(1) }")
    assert "E1003" in codes(errors(diags))


def test_duplicate_definition_e1004():
    diags = check("fn f() { let x = 1\n let x = 2 }")
    assert "E1004" in codes(errors(diags))


def test_duplicate_function_e1004():
    diags = check("fn f() { return }\nfn f() { return }")
    assert "E1004" in codes(errors(diags))


def test_bad_index_e1005():
    diags = check("fn f() { let x = 5\n let y = x[0] }")
    assert "E1005" in codes(errors(diags))


def test_bad_field_e1005():
    diags = check("struct Point { x: Int }\n"
                  "fn f() { let p = Point { x: 1 }\n let y = p.zzz }")
    assert "E1005" in codes(errors(diags))


def test_return_mismatch_e1006():
    diags = check("fn f() -> Int { return \"hi\" }")
    assert "E1006" in codes(errors(diags))


def test_uint64_literal_out_of_range():
    diags = check("fn f() { let x: UInt64 = 18446744073709551616 }")
    assert "E1001" in codes(errors(diags))


def test_uint64_literal_in_range_ok():
    diags = check("fn f() { let x: UInt64 = 18446744073709551615 }")
    assert errors(diags) == []


def test_no_implicit_int_to_uint64():
    diags = check("fn f() { let y: Int = 5\n let x: UInt64 = y }")
    assert "E1001" in codes(errors(diags))


def test_int_to_u64_conversion_ok():
    diags = check("fn f() { let r = int_to_u64(5) }")
    assert errors(diags) == []


def test_mut_ref_where_shared_expected():
    diags = check("fn take(r: &Int) -> Int { return 1 }\n"
                  "fn f() { let x = 1\n let y = take(&mut x) }")
    assert "E1001" in codes(errors(diags))


def test_shared_ref_ok():
    diags = check("fn take(r: &Int) -> Int { return 1 }\n"
                  "fn f() { let x = 1\n let y = take(&x) }")
    assert errors(diags) == []


def test_match_non_exhaustive_is_warning_only():
    diags = check("fn f(v: Option[Int]) -> Int {\n"
                  "  let y = match v { Some(x) => x }\n"
                  "  return y\n}")
    assert errors(diags) == []
    assert "W1001" in codes(diags)


def test_match_impossible_arm_is_error():
    diags = check("fn f(v: Int) -> Int {\n"
                  "  let y = match v { Some(x) => x, _ => 0 }\n"
                  "  return y\n}")
    assert "E1001" in codes(errors(diags))


def test_std_call_ok():
    diags = check("use std::sha256;\n"
                  "fn f() { let h = std::sha256::hex(\"abc\") }")
    assert errors(diags) == []


def test_unknown_std_module():
    diags = check("use std::nope;\nfn f() { return }")
    assert "E1002" in codes(errors(diags))


def test_method_push_wrong_type():
    diags = check("fn f() { let xs = [1, 2]\n xs.push(\"hi\") }")
    assert "E1001" in codes(errors(diags))


def test_enum_variant_arity():
    diags = check("enum Shape { Circle(Int), Rect(Int, Int) }\n"
                  "fn f() { let s = Shape::Rect(1) }")
    assert "E1003" in codes(errors(diags))


def test_contract_unknown_name():
    diags = check("fn f() -> Int contract Nope { return 1 }")
    assert "E1002" in codes(errors(diags))


def test_diagnostic_carries_location():
    diags = check("fn f() {\n  let x: Int = \"hi\"\n}")
    assert diags
    d = errors(diags)[0]
    assert d.file == "t.lat" and d.line == 2 and d.col >= 1


def test_borrowed_list_index_and_iterate():
    # Regression (Phase 4): reads through a shared borrow see the
    # borrowed type (SPEC §6) — indexing and iterating a &List[Int]
    # are valid, as is field access through a &Struct.
    src = """
fn total(xs: &List[Int]) -> Int {
    let mut sum: Int = 0
    for i in 0..len(xs) {
        sum = sum + xs[i]
    }
    return sum
}
fn total_for(xs: &List[Int]) -> Int {
    let mut sum: Int = 0
    for v in xs {
        sum = sum + v
    }
    return sum
}
struct Point { x: Int, y: Int }
fn get_x(p: &Point) -> Int {
    return p.x
}
"""
    assert errors(check(src)) == []
