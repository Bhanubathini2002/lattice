"""Verifier tests (SPEC §8): Z3 path, fallback path, termination, unsafe."""

import pytest

from lattice.parser import parse_source
from lattice.verifier import (
    HAS_Z3,
    check_termination,
    count_unsafe,
    results_to_diagnostics,
    verify_program,
    verify_source,
)


def _results(source, **kwargs):
    return verify_source(source, "test.lat", **kwargs)


def _by_name(results, name="C"):
    return next(r for r in results if r.name == name)


# ---------------------------------------------------------------------------
# Z3 path
# ---------------------------------------------------------------------------

INC = """
contract C { requires x > 0 ensures result > 0 }
fn inc(x: Int) -> Int contract C { return x + 1 }
"""

DEC = """
contract C { requires x > 0 ensures result > 0 }
fn dec(x: Int) -> Int contract C { return x - 1 }
"""


@pytest.mark.skipif(not HAS_Z3, reason="z3 not installed")
def test_z3_proves_true_contract():
    result = _by_name(_results(INC))
    assert result.status == "proved"
    assert result.method == "z3"
    assert result.counterexample is None


@pytest.mark.skipif(not HAS_Z3, reason="z3 not installed")
def test_z3_rejects_false_contract_with_counterexample():
    result = _by_name(_results(DEC))
    assert result.status == "failed"
    assert result.method == "z3"
    assert result.counterexample is not None
    # x=1 satisfies requires x>0; result = x-1 = 0 violates result>0.
    assert result.counterexample["x"] == 1
    assert result.counterexample["result"] == 0


@pytest.mark.skipif(not HAS_Z3, reason="z3 not installed")
def test_z3_proves_result_identity():
    src = """
contract C { requires x >= 0 ensures result == x }
fn id(x: Int) -> Int contract C { return x }
"""
    result = _by_name(_results(src))
    assert result.status == "proved"


@pytest.mark.skipif(not HAS_Z3, reason="z3 not installed")
def test_z3_proves_sorted_restatement():
    # sorted() is opaque: it can only be proved by restating a requires
    # about the same list handle.
    src = """
contract C { requires sorted(xs) ensures sorted(result) }
fn id(xs: List[Int]) -> List[Int] contract C { return xs }
"""
    result = _by_name(_results(src))
    assert result.status == "proved"


@pytest.mark.skipif(not HAS_Z3, reason="z3 not installed")
def test_z3_does_not_prove_sorted_from_nothing():
    # No requires about sortedness: the contract is false in general
    # (xs may be unsorted), so this must NOT be proved.
    src = """
contract C { requires len(xs) >= 0 ensures sorted(result) }
fn id(xs: List[Int]) -> List[Int] contract C { return xs }
"""
    result = _by_name(_results(src))
    assert result.status == "failed"


@pytest.mark.skipif(not HAS_Z3, reason="z3 not installed")
def test_z3_unknown_on_unsupported_construct():
    src = """
contract C { requires x > 0 ensures result > 0 }
fn f(x: Int) -> Int contract C {
    let mut y: Int = x
    while y > 0 { y = y - 1 }
    return y
}
"""
    result = _by_name(_results(src))
    # Body is too complex to bind `result`, and the ensures mentions it.
    assert result.status == "unknown"


@pytest.mark.skipif(not HAS_Z3, reason="z3 not installed")
def test_z3_unknown_when_body_too_complex_for_free_result():
    # Loop body: Z3 cannot bind result, so a sat answer is unknown,
    # never a spurious failure.
    src = """
contract C { requires x > 0 ensures result > 100 }
fn f(x: Int) -> Int contract C {
    let mut y: Int = x
    while y < 10 { y = y + 1 }
    return y
}
"""
    result = _by_name(_results(src))
    assert result.status == "unknown"


# ---------------------------------------------------------------------------
# Fallback path (forced: no z3)
# ---------------------------------------------------------------------------

def test_fallback_proves_len_equality():
    src = """
contract C { requires len(xs) >= 0 ensures len(result) == len(xs) }
fn id(xs: List[Int]) -> List[Int] contract C { return xs }
"""
    result = _by_name(_results(src, use_z3=False))
    assert result.status == "proved"
    assert result.method == "fallback"


def test_fallback_proves_len_equality_through_push():
    src = """
contract C { requires len(xs) >= 0 ensures len(result) == len(xs) + 1 }
fn f(xs: List[Int]) -> List[Int] contract C {
    let mut out: List[Int] = xs
    out.push(1)
    return out
}
"""
    result = _by_name(_results(src, use_z3=False))
    assert result.status == "proved"


def test_fallback_proves_linear_inequality():
    result = _by_name(_results(INC, use_z3=False))
    assert result.status == "proved"
    assert result.method == "fallback"


def test_fallback_unknown_on_unprovable():
    src = """
contract C { requires x > 0 ensures result > 100 }
fn inc(x: Int) -> Int contract C { return x + 1 }
"""
    result = _by_name(_results(src, use_z3=False))
    assert result.status == "unknown"
    assert result.method == "none"


def test_fallback_proves_bool_tautology():
    src = """
contract C { requires b ensures b || true }
fn f(b: Bool) -> Bool contract C { return b }
"""
    result = _by_name(_results(src, use_z3=False))
    assert result.status == "proved"


def test_fallback_never_reports_failed_for_unprovable():
    # Even a plainly false linear contract is "unknown" from the
    # fallback (it cannot exhibit a counterexample); only Z3 fails.
    result = _by_name(_results(DEC, use_z3=False))
    assert result.status == "unknown"


# ---------------------------------------------------------------------------
# Termination
# ---------------------------------------------------------------------------

def _fn(source):
    program = parse_source(source, "test.lat")
    fn = next(i for i in program.items if type(i).__name__ == "FnDef")
    contract = next((i for i in program.items
                     if type(i).__name__ == "Contract"), None)
    return fn, contract


def test_termination_accepts_decreasing_while():
    fn, contract = _fn("""
contract C { requires x >= 0 ensures result >= 0 }
fn f(x: Int) -> Int contract C {
    let mut y: Int = x
    while y > 0 decreases y { y = y - 1 }
    return y
}
""")
    assert check_termination(fn, contract)["status"] == "proved"


def test_termination_rejects_increasing_while():
    fn, contract = _fn("""
contract C { requires x >= 0 ensures result >= 0 }
fn f(x: Int) -> Int contract C {
    let mut y: Int = x
    while y > 0 decreases y { y = y + 1 }
    return y
}
""")
    assert check_termination(fn, contract)["status"] == "failed"


def test_termination_unknown_without_decreases():
    fn, contract = _fn("""
contract C { requires x >= 0 ensures result >= 0 terminates decreases x }
fn f(x: Int) -> Int contract C {
    let mut y: Int = x
    while y > 0 { y = y - 1 }
    return y
}
""")
    assert check_termination(fn, contract)["status"] == "unknown"


def test_termination_accepts_recursive_call():
    fn, contract = _fn("""
contract C { requires n >= 0 ensures result >= 0 terminates decreases n }
fn fact(n: Int) -> Int contract C {
    if n <= 1 { return 1 }
    return n * fact(n - 1)
}
""")
    assert check_termination(fn, contract)["status"] == "proved"


def test_termination_rejects_non_decreasing_recursion():
    fn, contract = _fn("""
contract C { requires n >= 0 ensures result >= 0 terminates decreases n }
fn f(n: Int) -> Int contract C {
    if n <= 0 { return 0 }
    return f(n)
}
""")
    assert check_termination(fn, contract)["status"] == "failed"


def test_termination_failed_contract_fails_check():
    src = """
contract C { requires x >= 0 ensures result >= 0 }
fn f(x: Int) -> Int contract C {
    let mut y: Int = x
    while y > 0 decreases y { y = y + 1 }
    return y
}
"""
    result = _by_name(_results(src, use_z3=False))
    assert result.status == "failed"


# ---------------------------------------------------------------------------
# unsafe
# ---------------------------------------------------------------------------

def test_unsafe_skipped_and_counted():
    src = """
contract C { requires x > 0 ensures result > 0 }
fn f(x: Int) -> Int contract C {
    unsafe { let y: Int = x }
    unsafe { let z: Int = x }
    return x + 1
}
"""
    program = parse_source(src, "test.lat")
    fn = next(i for i in program.items if type(i).__name__ == "FnDef")
    assert count_unsafe(fn.body) == 2
    result = _by_name(_results(src, use_z3=False))
    assert result.status == "unsafe-skipped"
    assert result.unsafe_count == 2
    assert result.method == "none"


def test_unsafe_diagnostic_is_loud_warning():
    src = """
contract C { requires x > 0 ensures result > 0 }
fn f(x: Int) -> Int contract C {
    unsafe { let y: Int = x }
    return x + 1
}
"""
    diagnostics = results_to_diagnostics(_results(src, use_z3=False), "test.lat")
    assert len(diagnostics) == 1
    diag = diagnostics[0]
    assert diag.code == "E4003"
    assert diag.severity == "warning"
    assert "UNSAFE" in diag.message


def test_failed_contract_diagnostic_is_e4001_error():
    diagnostics = results_to_diagnostics(_results(DEC, use_z3=False), "test.lat") \
        if not HAS_Z3 else results_to_diagnostics(_results(DEC), "test.lat")
    # DEC is failed under Z3; under the fallback it is unknown, so only
    # assert the E4001 shape when Z3 actually failed it.
    if HAS_Z3:
        assert len(diagnostics) == 1
        assert diagnostics[0].code == "E4001"
        assert diagnostics[0].severity == "error"
        assert "counterexample" in diagnostics[0].message


def test_unattached_contract_is_unknown():
    src = "contract Lonely { requires x > 0 ensures result > 0 }\n"
    result = _by_name(verify_program(parse_source(src, "test.lat"), "test.lat"),
                      name="Lonely")
    assert result.status == "unknown"


def test_contract_without_ensures_is_unknown():
    src = """
contract C { requires x > 0 }
fn f(x: Int) -> Int contract C { return x + 1 }
"""
    result = _by_name(_results(src, use_z3=False))
    assert result.status == "unknown"
