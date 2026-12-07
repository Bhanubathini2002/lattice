"""Interpreter tests (SPEC §10): full statement/expression coverage,
while-decreases enforcement, stdlib dispatch, recursion decreases."""

import pytest

from lattice.interpreter import Interpreter, RuntimeError_, run_program
from lattice.parser import parse_source


def run(src: str):
    prog = parse_source(src, "t.lat")
    return run_program(prog, "t.lat")


def test_struct_enum_and_match_expr():
    out = run("""
struct Point { x: Int, y: Int }
enum Shape { Circle(Int), Rect(Int, Int) }
fn main() effects { io } {
    let p = Point { x: 3, y: 4 }
    let s = Shape::Rect(2, 5)
    let v = match s { Circle(r) => r, Rect(w, h) => w * h, _ => 0 }
    print(p.x + v)
}
""")
    assert out == ["13"]


def test_match_statement():
    out = run("""
fn main() effects { io } {
    let o = Some(7)
    match o { Some(x) => print(x), None => print(0) }
}
""")
    assert out == ["7"]


def test_for_range_and_for_in_list():
    out = run("""
fn main() effects { io } {
    let total = 0
    for i in 0..4 {
        total = total + i
    }
    let xs = [10, 20]
    for v in xs {
        total = total + v
    }
    print(total)
}
""")
    # 0+1+2+3 = 6, +10+20 = 36
    assert out == ["36"]


def test_while_decreases_ok():
    out = run("""
fn main() effects { io } {
    let mut x = 3
    while x > 0 decreases x {
        x = x - 1
    }
    print(x)
}
""")
    assert out == ["0"]


def test_while_decreases_not_decreasing_raises():
    prog = parse_source("""
fn main() effects { io } {
    let mut x = 3
    while x > 0 decreases x {
        x = x + 1
    }
}
""", "t.lat")
    with pytest.raises(RuntimeError_):
        run_program(prog, "t.lat")


def test_string_concat_and_str():
    out = run("""
fn main() effects { io } {
    let s = "n=" + str(42)
    print(s)
}
""")
    assert out == ["n=42"]


def test_std_sha256_hex():
    out = run("""
use std::sha256;
fn main() effects { io } {
    print(std::sha256::hex("abc"))
}
""")
    assert out == ["ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"]


def test_std_sort_ints():
    out = run("""
use std::sort;
fn main() effects { io } {
    let xs = std::sort::sort_ints([3, 1, 2])
    print(xs)
}
""")
    assert out == ["[1, 2, 3]"]


def test_std_json_encode_decode():
    out = run("""
use std::json;
fn main() effects { io } {
    let s = std::json::encode([1, 2])
    print(s)
    let v = std::json::decode("[3, 4]")
    print(v)
}
""")
    assert out == ["[1, 2]", "[3, 4]"]


def test_std_crc32_and_map_helpers():
    out = run("""
use std::crc32;
use std::map;
fn main() effects { io } {
    print(std::crc32::crc32("abc"))
    let m = {"a": 1}
    let v = std::map::get(m, "a")
    print(v)
    std::map::set(m, "b", 2)
    print(m["b"])
}
""")
    assert out == ["891568578", "Some(1)", "2"]


def test_borrow_expression_evaluates():
    out = run("""
fn main() effects { io } {
    let xs = [1, 2]
    let r = &xs
    print(r)
    let m = &mut xs
    print(m)
}
""")
    assert out == ["[1, 2]", "[1, 2]"]


def test_recursion_decreases_ok():
    out = run("""
fn count(n: Int) -> Int decreases n {
    if n <= 0 { return 0 }
    return count(n - 1) + 1
}
fn main() effects { io } {
    print(count(3))
}
""")
    assert out == ["3"]


def test_recursion_decreases_violation_raises():
    prog = parse_source("""
fn bad(n: Int) -> Int decreases n {
    return bad(n)
}
fn main() effects { io } {
    print(bad(3))
}
""", "t.lat")
    with pytest.raises(RuntimeError_):
        run_program(prog, "t.lat")


def test_int_to_u64_ok_and_err():
    out = run("""
fn main() effects { io } {
    let ok = int_to_u64(5)
    print(ok)
    let bad = int_to_u64(-1)
    print(bad)
}
""")
    assert out == ["Ok(5)", "Err(-1 is out of UInt64 range)"]
