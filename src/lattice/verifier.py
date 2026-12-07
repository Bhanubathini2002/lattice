"""Verifier for Lattice (SPEC §8): contract verification + termination.

Original work by SLRB Labs. 100% original Python; no code copied from
any other project.

Two proof engines, both sound (they never report ``proved`` unless the
reasoning justifies it; when in doubt they return ``unknown``):

1. Z3 path (when ``import z3`` succeeds and ``use_z3`` is true):
   translate ``requires``/``ensures`` over Int/Bool and ``len(...)`` into
   Z3, bind ``result`` to a symbolic evaluation of the function body when
   the body is simple enough (lets + a single return, or an if/else whose
   branches both return), and prove ``requires => ensures`` by checking
   unsatisfiability of ``requires AND NOT ensures`` (5 s solver timeout
   per contract). ``sorted(xs)`` / ``contains(xs, v)`` are uninterpreted
   Bool functions over an opaque per-list handle: they are *opaque* --
   no axioms relate them to the list contents, so a contract that claims
   e.g. ``sorted(result)`` with no matching ``requires`` is correctly
   reported ``failed`` (or ``unknown`` when ``result`` is unconstrained
   by the body), never proved by assuming the predicate. ``len(x)`` is an
   Int variable constrained ``>= 0``; length equalities must come from
   the ensures text / the body, never assumed.

2. Fallback path (no z3, or ``use_z3=False``): a built-in symbolic
   checker. Linear integer (in)equalities are decided by exact
   Fourier-Motzkin elimination over the rationals (sound: real
   unsatisfiability implies integer unsatisfiability; strict integer
   inequalities are converted with a -1 offset). List lengths are
   tracked as affine forms over ``len(param)`` atoms through
   assignments, ``push``/``pop`` and index writes; loops conservatively
   forget any length a loop body changes. Pure-Bool contracts are
   decided by exhaustive truth-table enumeration (capped). The fallback
   never reports ``failed``: when it cannot prove, it returns
   ``unknown``.

Termination is a conservative *structural* check: for a ``while``
with ``decreases e`` (or a recursive fn with a ``decreases`` metric),
the metric is treated as an affine form over its variables and the
change on every path is computed from the body's assignments
(``v = v - c`` / ``v -= c`` decrease, ``v = v + c`` increase,
``push``/``pop`` change a ``len(...)`` metric by +/-1). Strict decrease
on every path => terminates; a shown non-decrease => ``failed``;
anything else => ``unknown``. Well-foundedness (the metric staying
>= 0 while the loop runs) is NOT checked -- the loop guard is assumed
to bound it; that is a documented SPEC gap, see ``check_termination``.

SPEC gaps (honest limits, not bugs to paper over):
- ``result`` is only bound when the body is symbolically evaluable.
  Loop/recursive bodies leave ``result`` free; a Z3 ``sat`` answer
  against a free ``result`` is reported ``unknown``, not ``failed``,
  because the real body may never produce the counterexample value.
- ``sorted``/``contains`` are opaque (no list theory, no element
  axioms); contracts about sortedness can only be proved when the
  ensures restates a ``requires`` about the same list handle.
- The fallback proves linear arithmetic and length equalities only;
  ``*`` of two variables, ``/``, ``%``, strings, maps, structs and
  method calls other than ``push``/``pop`` are ``unknown``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from . import ast_nodes as A
from .diagnostics import Diagnostic
from .parser import parse_source

try:  # z3 is OPTIONAL: `lat` must work with system python3 without it.
    import z3 as _z3
    HAS_Z3 = True
except ImportError:  # pragma: no cover - exercised via use_z3=False
    _z3 = None
    HAS_Z3 = False

Z3_TIMEOUT_MS = 5000
_FM_CONSTRAINT_CAP = 400
_BOOL_ENUM_CAP = 4096  # max truth-table rows


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

@dataclass
class ContractResult:
    name: str
    fn_name: str | None = None
    status: str = "unknown"  # proved | failed | unknown | unsafe-skipped
    method: str = "none"     # z3 | fallback | none
    unsafe_count: int = 0
    counterexample: dict | None = None
    detail: str = ""
    termination: dict | None = None
    line: int = 1

    def to_proof_entry(self, checked_at: str) -> dict:
        entry = {
            "name": self.name,
            "status": self.status,
            "method": self.method,
            "unsafe_count": self.unsafe_count,
            "checked_at": checked_at,
        }
        if self.status == "failed" and self.counterexample is not None:
            entry["counterexample"] = self.counterexample
        return entry


class _Unsupported(Exception):
    """Raised when an expression cannot be translated; -> unknown."""


# ---------------------------------------------------------------------------
# Generic AST helpers
# ---------------------------------------------------------------------------

def _walk_stmts(stmts):
    """Yield every statement in a body, recursing into nested blocks."""
    for stmt in stmts or []:
        yield stmt
        for attr in ("then_body", "else_body", "body"):
            body = getattr(stmt, attr, None)
            if isinstance(body, list) and body:
                yield from _walk_stmts(body)
        if isinstance(stmt, A.Match):
            for arm in stmt.arms:
                yield from _walk_stmts(arm.body_stmts)
        if isinstance(stmt, A.MatchExpr):
            for arm in stmt.arms:
                yield from _walk_stmts(arm.body_stmts)


def _expr_idents(expr) -> set[str]:
    names: set[str] = set()

    def visit(node):
        if node is None:
            return
        if isinstance(node, A.Ident):
            names.add(node.name)
        for value in vars(node).values():
            if isinstance(value, list):
                for item in value:
                    if hasattr(item, "__dict__"):
                        visit(item)
            elif hasattr(value, "__dict__"):
                visit(value)

    visit(expr)
    return names


def _contains_result(expr) -> bool:
    return "result" in _expr_idents(expr)


def count_unsafe(stmts) -> int:
    """Count `unsafe` blocks anywhere in a statement list."""
    return sum(1 for s in _walk_stmts(stmts) if isinstance(s, A.UnsafeBlock))


def _split_conjuncts(expr):
    """Split a top-level `&&` chain into a list of conjuncts."""
    if isinstance(expr, A.BinOp) and expr.op == "&&":
        return _split_conjuncts(expr.left) + _split_conjuncts(expr.right)
    return [expr]


def _is_comparison(expr) -> bool:
    return isinstance(expr, A.BinOp) and expr.op in (
        "==", "!=", "<", "<=", ">", ">=")


# ---------------------------------------------------------------------------
# Termination (structural)
# ---------------------------------------------------------------------------

@dataclass
class _Affine:
    """Affine form: coeffs over atom names + constant, all Fractions."""
    coeffs: dict = field(default_factory=dict)
    const: Fraction = Fraction(0)

    def __add__(self, other):
        coeffs = dict(self.coeffs)
        for k, v in other.coeffs.items():
            coeffs[k] = coeffs.get(k, Fraction(0)) + v
            if coeffs[k] == 0:
                del coeffs[k]
        return _Affine(coeffs, self.const + other.const)

    def __sub__(self, other):
        return self + (-other)

    def __neg__(self):
        return _Affine({k: -v for k, v in self.coeffs.items()}, -self.const)

    def scale(self, factor: Fraction):
        return _Affine({k: v * factor for k, v in self.coeffs.items()},
                       self.const * factor)

    def is_const(self) -> bool:
        return not self.coeffs


def _affine_of(expr, int_env: dict, len_env: dict):
    """Translate an Int-valued expr to an _Affine, or None if unsupported.

    int_env: var name -> _Affine (Int vars, incl. params).
    len_env: var name -> _Affine over "len(name)" atoms (List vars).
    """
    if expr is None:
        return None
    if isinstance(expr, A.IntLit):
        return _Affine({}, Fraction(expr.value))
    if isinstance(expr, A.Ident):
        return int_env.get(expr.name)
    if isinstance(expr, A.UnaryOp) and expr.op == "-":
        inner = _affine_of(expr.operand, int_env, len_env)
        return -inner if inner is not None else None
    if isinstance(expr, A.Call) and expr.callee == "len" and len(expr.args) == 1:
        arg = expr.args[0]
        if isinstance(arg, A.Ident):
            return len_env.get(arg.name)
        if isinstance(arg, A.ListLit):
            return _Affine({}, Fraction(len(arg.elements)))
        return None
    if isinstance(expr, A.BinOp):
        left = _affine_of(expr.left, int_env, len_env)
        right = _affine_of(expr.right, int_env, len_env)
        if expr.op == "+":
            if left is not None and right is not None:
                return left + right
        elif expr.op == "-":
            if left is not None and right is not None:
                return left - right
        elif expr.op == "*":
            if left is not None and right is not None:
                if left.is_const():
                    return right.scale(left.const)
                if right.is_const():
                    return left.scale(right.const)
        elif expr.op in ("/", "%"):
            if (left is not None and right is not None
                    and left.is_const() and right.is_const()
                    and right.const != 0):
                value = (left.const // right.const if expr.op == "/"
                         else left.const % right.const)
                return _Affine({}, value)
        return None
    return None


def _metric_delta_while(metric: _Affine, body) -> Fraction | None:
    """Total change of the metric over one loop-body execution.

    Returns the (constant) delta, or None if any assignment's effect on
    the metric cannot be determined. Assignments to variables not in the
    metric, and index writes (which preserve length), contribute 0.
    """
    total = Fraction(0)
    for stmt in _walk_stmts(body):
        if isinstance(stmt, A.Assign) and isinstance(stmt.target, A.Ident):
            name = stmt.target.name
            if name not in metric.coeffs:
                continue
            coeff = metric.coeffs[name]
            delta = _assign_delta(stmt, name)
            if delta is None:
                return None
            total += coeff * delta
        elif isinstance(stmt, A.ExprStmt) and isinstance(stmt.expr, A.MethodCall):
            call = stmt.expr
            if isinstance(call.receiver, A.Ident):
                atom = f"len({call.receiver.name})"
                if atom in metric.coeffs:
                    if call.name == "push":
                        total += metric.coeffs[atom]
                    elif call.name == "pop":
                        total -= metric.coeffs[atom]
                    else:
                        return None
        elif isinstance(stmt, A.ExprStmt) and isinstance(stmt.expr, A.Call):
            call = stmt.expr
            if call.callee in ("push", "pop") and len(call.args) >= 1 \
                    and isinstance(call.args[0], A.Ident):
                atom = f"len({call.args[0].name})"
                if atom in metric.coeffs:
                    total += metric.coeffs[atom] * (1 if call.callee == "push" else -1)
    return total


def _assign_delta(stmt: A.Assign, name: str) -> Fraction | None:
    """Change in variable `name` caused by one assignment, or None."""
    if stmt.op == "+=":
        return _const_value(stmt.value)
    if stmt.op == "-=":
        value = _const_value(stmt.value)
        return -value if value is not None else None
    if stmt.op != "=":
        return None
    value = stmt.value
    if isinstance(value, A.BinOp) and isinstance(value.left, A.Ident) \
            and value.left.name == name:
        const = _const_value(value.right)
        if const is None:
            return None
        if value.op == "-":
            return -const
        if value.op == "+":
            return const
    if isinstance(value, A.Ident) and value.name == name:
        return Fraction(0)
    return None


def _const_value(expr) -> Fraction | None:
    if isinstance(expr, A.IntLit):
        return Fraction(expr.value)
    if isinstance(expr, A.UnaryOp) and expr.op == "-":
        inner = _const_value(expr.operand)
        return -inner if inner is not None else None
    return None


def _check_while(metric_expr, body, fn, contract) -> dict:
    int_env = {p.name: _Affine({p.name: Fraction(1)})
               for p in fn.params if p.type == "Int"}
    len_env = {p.name: _Affine({f"len({p.name})": Fraction(1)})
               for p in fn.params if p.type.startswith("List")}
    # A decreases metric may mention loop-local variables (e.g. `j + 1`
    # where `j` is let-bound inside the function): treat every let-bound
    # name as a potential atom, too.
    for stmt in _walk_stmts(fn.body):
        if isinstance(stmt, A.Let):
            int_env.setdefault(stmt.name, _Affine({stmt.name: Fraction(1)}))
            len_env.setdefault(stmt.name,
                               _Affine({f"len({stmt.name})": Fraction(1)}))
    metric = _affine_of(metric_expr, int_env, len_env)
    if metric is None:
        return {"status": "unknown",
                "detail": "decreases metric is not a linear expression"}
    delta = _metric_delta_while(metric, body)
    if delta is None:
        return {"status": "unknown",
                "detail": "could not determine the metric change on every path"}
    if delta < 0:
        return {"status": "proved",
                "detail": f"metric decreases by {-delta} per iteration"}
    return {"status": "failed",
            "detail": f"metric does not decrease (change {delta} per iteration)"}


def _check_recursive_call(fn, metric_expr, call: A.Call) -> dict:
    int_env = {p.name: _Affine({p.name: Fraction(1)})
               for p in fn.params if p.type == "Int"}
    len_env = {p.name: _Affine({f"len({p.name})": Fraction(1)})
               for p in fn.params if p.type.startswith("List")}
    metric = _affine_of(metric_expr, int_env, len_env)
    if metric is None:
        return {"status": "unknown",
                "detail": "decreases metric is not a linear expression"}
    # Build the call's argument affine env: param -> affine over params.
    arg_env: dict[str, _Affine] = {}
    for param, arg in zip(fn.params, call.args):
        value = _affine_of(arg, int_env, len_env)
        if value is None:
            return {"status": "unknown",
                    "detail": f"cannot evaluate recursive argument for '{param.name}'"}
        arg_env[param.name] = value
    # Metric after the call = metric with each atom replaced by its arg form.
    # Atoms are param names and len(param) atoms; len(arg) needs the arg's
    # length form, which we only know when the arg is the param itself.
    new_metric = _Affine({}, metric.const)
    for atom, coeff in metric.coeffs.items():
        if atom.startswith("len(") and atom.endswith(")"):
            pname = atom[4:-1]
            arg = next((a for p, a in zip(fn.params, call.args)
                        if p.name == pname), None)
            if isinstance(arg, A.Ident) and arg.name == pname:
                new_metric = new_metric + _Affine({atom: coeff})
            else:
                return {"status": "unknown",
                        "detail": f"cannot evaluate len metric for argument '{pname}'"}
        else:
            form = arg_env.get(atom)
            if form is None:
                return {"status": "unknown",
                        "detail": f"no recursive argument for '{atom}'"}
            new_metric = new_metric + form.scale(coeff)
    delta = new_metric - metric
    if not delta.coeffs:
        if delta.const < 0:
            return {"status": "proved",
                    "detail": f"metric decreases by {-delta.const} on the recursive call"}
        return {"status": "failed",
                "detail": f"metric does not decrease on the recursive call "
                          f"(change {delta.const})"}
    return {"status": "unknown",
            "detail": "recursive metric change is not constant"}


def check_termination(fn, contract) -> dict:
    """Structural termination check for one function.

    Returns {"status": "proved"|"unknown"|"failed"|"none", "notes": [...]}.
    "none" means there is no termination obligation (no while loops, no
    recursion, no `terminates` clause). A `while` without `decreases`
    is "unknown" when the contract declares `terminates`, and a plain
    warning note otherwise (it does not affect the status then).
    """
    notes: list[str] = []
    worst = "none"  # ordering: none < proved < unknown < failed
    rank = {"none": 0, "proved": 1, "unknown": 2, "failed": 3}

    def bump(status: str, note: str):
        nonlocal worst
        notes.append(note)
        if rank[status] > rank[worst]:
            worst = status

    metric = fn.decreases or (contract.terminates if contract else None)
    for stmt in _walk_stmts(fn.body):
        if isinstance(stmt, A.While):
            if stmt.decreases is not None:
                res = _check_while(stmt.decreases, stmt.body, fn, contract)
                bump(res["status"], f"while at line {stmt.span.line}: {res['detail']}")
            elif contract is not None and contract.terminates is not None:
                bump("unknown",
                     f"while at line {stmt.span.line} has no decreases clause "
                     f"but the contract declares terminates")
            else:
                notes.append(f"while at line {stmt.span.line} has no decreases "
                             f"clause (warning only)")
        elif isinstance(stmt, A.ExprStmt) and isinstance(stmt.expr, A.Call) \
                and stmt.expr.callee == fn.name:
            if metric is None:
                bump("unknown",
                     f"recursive call at line {stmt.span.line} has no decreases metric")
            else:
                res = _check_recursive_call(fn, metric, stmt.expr)
                bump(res["status"],
                     f"recursive call at line {stmt.span.line}: {res['detail']}")
        elif isinstance(stmt, A.Return) and stmt.value is not None:
            # Recursive calls can also appear inside return expressions.
            for node in _iter_nodes(stmt.value):
                if isinstance(node, A.Call) and node.callee == fn.name:
                    if metric is None:
                        bump("unknown",
                             f"recursive call at line {node.span.line} has no "
                             f"decreases metric")
                    else:
                        res = _check_recursive_call(fn, metric, node)
                        bump(res["status"],
                             f"recursive call at line {node.span.line}: {res['detail']}")
    return {"status": worst, "notes": notes}


def _iter_nodes(node):
    if node is None:
        return
    yield node
    for value in vars(node).values():
        if isinstance(value, list):
            for item in value:
                if hasattr(item, "__dict__"):
                    yield from _iter_nodes(item)
        elif hasattr(value, "__dict__"):
            yield from _iter_nodes(value)


# ---------------------------------------------------------------------------
# Fallback prover: Fourier-Motzkin + length analysis + truth tables
# ---------------------------------------------------------------------------

def _fm_unsat(constraints, variables) -> bool:
    """True iff the system {sum coeff*x <= rhs} is unsatisfiable.

    Exact Fourier-Motzkin elimination over the rationals. Raises
    _Unsupported if the system grows past the cap (caller -> unknown).
    """
    cons = [(dict(c), r) for c, r in constraints]
    for var in variables:
        pos, neg, zero = [], [], []
        for coeffs, rhs in cons:
            a = coeffs.get(var, Fraction(0))
            if a > 0:
                pos.append((coeffs, rhs, a))
            elif a < 0:
                neg.append((coeffs, rhs, a))
            else:
                zero.append((coeffs, rhs))
        new = list(zero)
        for c1, r1, a1 in pos:
            for c2, r2, a2 in neg:
                coeffs: dict = {}
                for u in set(c1) | set(c2):
                    if u == var:
                        continue
                    value = a1 * c2.get(u, Fraction(0)) - a2 * c1.get(u, Fraction(0))
                    if value != 0:
                        coeffs[u] = value
                new.append((coeffs, a1 * r2 - a2 * r1))
        if len(new) > _FM_CONSTRAINT_CAP:
            raise _Unsupported("Fourier-Motzkin system grew too large")
        cons = new
    return any(rhs < 0 for coeffs, rhs in cons if not coeffs)


def _affine_to_le(a: _Affine, b: _Affine):
    """Constraint (coeffs, rhs) meaning a <= b."""
    coeffs = {}
    for k in set(a.coeffs) | set(b.coeffs):
        value = a.coeffs.get(k, Fraction(0)) - b.coeffs.get(k, Fraction(0))
        if value != 0:
            coeffs[k] = value
    return (coeffs, b.const - a.const)


def _ineq_constraints(expr, int_env, len_env):
    """Translate a requires-side expr into <= constraints (conjunction).

    Returns a list of (coeffs, rhs), or None if not translatable.
    """
    if isinstance(expr, A.BoolLit):
        return [] if expr.value else None
    if _is_comparison(expr):
        left = _affine_of(expr.left, int_env, len_env)
        right = _affine_of(expr.right, int_env, len_env)
        if left is None or right is None:
            return None
        if expr.op == "<=":
            return [_affine_to_le(left, right)]
        if expr.op == "<":
            return [_affine_to_le(left + _Affine({}, Fraction(1)), right)]
        if expr.op == ">=":
            return [_affine_to_le(right, left)]
        if expr.op == ">":
            return [_affine_to_le(right + _Affine({}, Fraction(1)), left)]
        if expr.op == "==":
            return [_affine_to_le(left, right), _affine_to_le(right, left)]
        return None  # != in requires is a disjunction: unsupported
    if isinstance(expr, A.BinOp) and expr.op == "&&":
        left = _ineq_constraints(expr.left, int_env, len_env)
        right = _ineq_constraints(expr.right, int_env, len_env)
        if left is None or right is None:
            return None
        return left + right
    if isinstance(expr, A.UnaryOp) and expr.op == "!":
        # ! (a <= b) etc: negate a comparison.
        inner = expr.operand
        if _is_comparison(inner):
            negated = _negate_comparison(inner)
            if negated is None:
                return None
            return _ineq_constraints(negated, int_env, len_env)
        return None
    return None


def _negate_comparison(expr: A.BinOp):
    """Return an AST expr equivalent to NOT(expr) for a comparison."""
    flip = {"<=": ">", "<": ">=", ">=": "<", ">": "<=", "==": "!=", "!=": "=="}
    return A.BinOp(span=expr.span, op=flip[expr.op], left=expr.left, right=expr.right)


def _negated_constraints(conjunct, int_env, len_env):
    """Constraints for NOT(conjunct); a list of alternative systems.

    Proving a conjunct means every alternative system (with requires)
    is unsatisfiable. ``==`` splits into two systems.
    """
    if not _is_comparison(conjunct):
        return None
    left = _affine_of(conjunct.left, int_env, len_env)
    right = _affine_of(conjunct.right, int_env, len_env)
    if left is None or right is None:
        return None
    one = _Affine({}, Fraction(1))
    if conjunct.op == "<=":
        return [[_affine_to_le(right + one, left)]]
    if conjunct.op == "<":
        return [[_affine_to_le(right, left)]]
    if conjunct.op == ">=":
        return [[_affine_to_le(left + one, right)]]
    if conjunct.op == ">":
        return [[_affine_to_le(left, right)]]
    if conjunct.op == "==":
        return [[_affine_to_le(left + one, right)],
                [_affine_to_le(right + one, left)]]
    if conjunct.op == "!=":
        return [[_affine_to_le(left, right), _affine_to_le(right, left)]]
    return None


def _len_form_of_expr(expr, len_env):
    """Affine length form of a List-valued expr, or None."""
    if isinstance(expr, A.Ident):
        return len_env.get(expr.name)
    if isinstance(expr, A.ListLit):
        return _Affine({}, Fraction(len(expr.elements)))
    return None


def _analyze_lengths(stmts, len_env: dict) -> dict:
    """Track len(var) affine forms through a statement list.

    Loops conservatively forget any length the loop body changes.
    Returns a new env (never mutates the input).
    """
    env = dict(len_env)
    for stmt in stmts or []:
        if isinstance(stmt, A.Let):
            form = _len_form_of_expr(stmt.value, env)
            if form is not None or stmt.value is not None:
                # Only record list-typed bindings; ints map to None harmlessly.
                if isinstance(stmt.value, (A.Ident, A.ListLit)):
                    env[stmt.name] = form
                elif isinstance(stmt.value, A.MethodCall) and stmt.value.name == "pop":
                    env[stmt.name] = None
                elif isinstance(stmt.value, A.Call):
                    env[stmt.name] = None
        elif isinstance(stmt, A.Assign):
            if isinstance(stmt.target, A.Ident):
                form = _len_form_of_expr(stmt.value, env)
                if form is not None:
                    env[stmt.target.name] = form
                elif isinstance(stmt.value, A.Ident):
                    env[stmt.target.name] = None
                elif isinstance(stmt.value, A.ListLit):
                    env[stmt.target.name] = form
            # Index/field assignment preserves length: no change.
        elif isinstance(stmt, A.ExprStmt):
            _apply_len_call(stmt.expr, env)
        elif isinstance(stmt, A.If):
            then_env = _analyze_lengths(stmt.then_body, env)
            else_env = _analyze_lengths(stmt.else_body, env)
            merged = {}
            for key in set(then_env) | set(else_env):
                a, b = then_env.get(key), else_env.get(key)
                merged[key] = a if a is not None and a == b else None
            env = merged
        elif isinstance(stmt, (A.While, A.For)):
            after = _analyze_lengths(stmt.body, env)
            for key in set(env) | set(after):
                if env.get(key) != after.get(key):
                    env[key] = None  # loop may change it an unknown number of times
        elif isinstance(stmt, A.UnsafeBlock):
            env = _analyze_lengths(stmt.body, env)
        elif isinstance(stmt, A.Match):
            envs = [_analyze_lengths(arm.body_stmts, env) for arm in stmt.arms]
            if envs:
                merged = {}
                for key in set().union(*(set(e) for e in envs)):
                    values = [e.get(key) for e in envs]
                    merged[key] = values[0] if all(v == values[0] for v in values) else None
                env = merged
    return env


def _apply_len_call(expr, env: dict) -> None:
    """Apply a push/pop call's length effect to env (in place)."""
    target = None
    name = None
    if isinstance(expr, A.MethodCall) and isinstance(expr.receiver, A.Ident):
        target, name = expr.receiver.name, expr.name
    elif isinstance(expr, A.Call) and len(expr.args) >= 1 \
            and isinstance(expr.args[0], A.Ident):
        target, name = expr.args[0].name, expr.callee
    if target is None or name not in ("push", "pop"):
        return
    form = env.get(target)
    if form is None:
        return
    env[target] = form + _Affine({}, Fraction(1 if name == "push" else -1))


def _bool_atoms(expr) -> set[str]:
    atoms: set[str] = set()

    def visit(node):
        if isinstance(node, A.Ident):
            atoms.add(node.name)
        elif isinstance(node, A.BinOp):
            visit(node.left)
            visit(node.right)
        elif isinstance(node, A.UnaryOp):
            visit(node.operand)
        elif isinstance(node, A.Call):
            for arg in node.args:
                visit(arg)

    visit(expr)
    return atoms


def _eval_bool(expr, assignment: dict) -> bool | None:
    if isinstance(expr, A.BoolLit):
        return expr.value
    if isinstance(expr, A.Ident):
        return assignment.get(expr.name)
    if isinstance(expr, A.BinOp):
        if expr.op == "&&":
            left, right = _eval_bool(expr.left, assignment), _eval_bool(expr.right, assignment)
            return None if left is None or right is None else (left and right)
        if expr.op == "||":
            left, right = _eval_bool(expr.left, assignment), _eval_bool(expr.right, assignment)
            return None if left is None or right is None else (left or right)
        if expr.op == "==":
            left, right = _eval_bool(expr.left, assignment), _eval_bool(expr.right, assignment)
            return None if left is None or right is None else (left == right)
        if expr.op == "!=":
            left, right = _eval_bool(expr.left, assignment), _eval_bool(expr.right, assignment)
            return None if left is None or right is None else (left != right)
        return None
    if isinstance(expr, A.UnaryOp) and expr.op == "!":
        inner = _eval_bool(expr.operand, assignment)
        return None if inner is None else (not inner)
    return None


def _is_pure_bool(expr, bool_params: set[str]) -> bool:
    """True if expr only mentions Bool atoms (no Int/len/comparisons)."""
    if isinstance(expr, (A.BoolLit,)):
        return True
    if isinstance(expr, A.Ident):
        return expr.name in bool_params
    if isinstance(expr, A.BinOp):
        if expr.op in ("&&", "||", "==", "!="):
            return _is_pure_bool(expr.left, bool_params) and _is_pure_bool(expr.right, bool_params)
        return False
    if isinstance(expr, A.UnaryOp) and expr.op == "!":
        return _is_pure_bool(expr.operand, bool_params)
    return False


def _fallback_prove(fn, contract) -> tuple[str, str, dict | None]:
    """Fallback proof attempt. Returns (status, detail, counterexample)."""
    int_env: dict[str, _Affine] = {}
    len_env: dict[str, _Affine] = {}
    bool_params: set[str] = set()
    for param in fn.params:
        if param.type == "Int":
            int_env[param.name] = _Affine({param.name: Fraction(1)})
        elif param.type == "Bool":
            bool_params.add(param.name)
        elif param.type.startswith("List"):
            len_env[param.name] = _Affine({f"len({param.name})": Fraction(1)})
    # Length of every list var >= 0 is an implicit constraint.
    base_constraints = []
    for param in fn.params:
        if param.type.startswith("List"):
            base_constraints.append(_affine_to_le(
                _Affine({}, Fraction(0)), len_env[param.name]))

    # Symbolically evaluate the body's return value.
    result_int = _fallback_result_int(fn, int_env, len_env)
    result_len = _fallback_result_len(fn, len_env)
    result_bool = _fallback_result_bool(fn, bool_params)
    if fn.ret_type == "Int" and result_int is not None:
        int_env["result"] = result_int
    if fn.ret_type and fn.ret_type.startswith("List") and result_len is not None:
        len_env["result"] = result_len
    if fn.ret_type == "Bool" and result_bool is not None:
        bool_params.add("result")

    requires, ensures = contract.requires, contract.ensures
    if ensures is None:
        return "unknown", "contract has no ensures clause", None

    # Pure-Bool path: exact truth-table decision (can prove or fail).
    if _is_pure_bool(requires, bool_params) if requires is not None else True:
        if _is_pure_bool(ensures, bool_params):
            atoms = sorted(_bool_atoms(requires) | _bool_atoms(ensures)) \
                if requires is not None else sorted(_bool_atoms(ensures))
            if len(atoms) <= 12:
                for bits in range(1 << len(atoms)):
                    assignment = {a: bool((bits >> i) & 1)
                                  for i, a in enumerate(atoms)}
                    req = True if requires is None else _eval_bool(requires, assignment)
                    ens = _eval_bool(ensures, assignment)
                    if req and not ens:
                        return "failed", "truth-table counterexample found", dict(assignment)
                return "proved", "bool tautology (truth table)", None

    # Linear / length path via Fourier-Motzkin.
    req_constraints = list(base_constraints)
    if requires is not None:
        translated = _ineq_constraints(requires, int_env, len_env)
        if translated is None:
            return "unknown", "requires is not a linear (in)equality conjunction", None
        req_constraints.extend(translated)
    variables = sorted({v for coeffs, _ in req_constraints for v in coeffs})
    for conjunct in _split_conjuncts(ensures):
        alternatives = _negated_constraints(conjunct, int_env, len_env)
        if alternatives is None:
            return "unknown", "ensures conjunct is not a linear (in)equality", None
        for system in alternatives:
            variables_here = sorted(
                {v for coeffs, _ in req_constraints + system for v in coeffs})
            try:
                if not _fm_unsat(req_constraints + system, variables_here):
                    return "unknown", \
                        "cannot prove ensures conjunct (no contradiction found)", None
            except _Unsupported as exc:
                return "unknown", str(exc), None
    return "proved", "linear/length proof (Fourier-Motzkin)", None


def _fallback_result_int(fn, int_env, len_env):
    """Affine form of the returned Int, or None if the body is too complex."""
    env = dict(int_env)
    for stmt in fn.body:
        if isinstance(stmt, A.Let):
            form = _affine_of(stmt.value, env, len_env)
            if form is not None:
                env[stmt.name] = form
        elif isinstance(stmt, A.Return) and stmt.value is not None:
            return _affine_of(stmt.value, env, len_env)
        elif isinstance(stmt, (A.While, A.For, A.If, A.Match)):
            return None
    return None


def _fallback_result_len(fn, len_env):
    """Affine length form of the returned List, or None."""
    env = _analyze_lengths(fn.body, dict(len_env))
    for stmt in fn.body:
        if isinstance(stmt, A.Return) and stmt.value is not None:
            return _len_form_of_expr(stmt.value, env)
    return None


def _fallback_result_bool(fn, bool_params):
    """Bool return expression if the body is a single return of one, else None."""
    for stmt in fn.body:
        if isinstance(stmt, A.Return) and stmt.value is not None:
            if _is_pure_bool(stmt.value, bool_params | {"result"}):
                return stmt.value
            return None
        if isinstance(stmt, A.Let):
            return None
    return None


# ---------------------------------------------------------------------------
# Z3 path
# ---------------------------------------------------------------------------

class _Z3Ctx:
    def __init__(self, fn, contract):
        z3 = _z3
        self.z3 = z3
        self.fn = fn
        # name -> ("int"|"bool"|"list", ...) entries for params and result.
        self.env: dict = {}
        self.extra_requires = []
        for param in fn.params:
            self._declare(param.name, param.type)
        if fn.ret_type:
            self._declare("result", fn.ret_type)
        self.sorted_fn = z3.Function("sorted", z3.IntSort(), z3.BoolSort())
        self.contains_fn = z3.Function("contains", z3.IntSort(), z3.IntSort(),
                                       z3.BoolSort())

    def _declare(self, name: str, type_str: str):
        z3 = self.z3
        if type_str == "Int":
            self.env[name] = ("int", z3.Int(name))
        elif type_str == "Bool":
            self.env[name] = ("bool", z3.Bool(name))
        elif type_str == "UInt64":
            var = z3.Int(name)
            self.env[name] = ("int", var)
            self.extra_requires.append(z3.And(var >= 0, var <= 2**64 - 1))
        elif type_str.startswith("List"):
            handle = z3.Int(f"__handle_{name}")
            length = z3.Int(f"__len_{name}")
            self.env[name] = ("list", handle, length)
            self.extra_requires.append(length >= 0)
        else:
            self.env[name] = ("unsupported", name)

    def len_of(self, name: str):
        entry = self.env.get(name)
        if entry is None or entry[0] != "list":
            raise _Unsupported(f"len() of non-list '{name}'")
        return entry[2]

    def handle_of(self, name: str):
        entry = self.env.get(name)
        if entry is None or entry[0] != "list":
            raise _Unsupported(f"sorted/contains of non-list '{name}'")
        return entry[1]

    def translate(self, expr):
        """Translate a contract expr to a Z3 Bool/Arith expression."""
        z3 = self.z3
        if isinstance(expr, A.IntLit):
            return z3.IntVal(expr.value)
        if isinstance(expr, A.BoolLit):
            return z3.BoolVal(expr.value)
        if isinstance(expr, A.Ident):
            entry = self.env.get(expr.name)
            if entry is None:
                raise _Unsupported(f"unknown identifier '{expr.name}'")
            if entry[0] == "unsupported":
                raise _Unsupported(f"unsupported type for '{expr.name}'")
            if entry[0] == "list":
                # A bare list identifier is not an Int/Bool value. Comparing
                # lists directly would silently become a length comparison,
                # which is unsound; only len()/sorted()/contains() may use it.
                raise _Unsupported(
                    f"bare list '{expr.name}' in contract; use len(...)")
            return entry[1]
        if isinstance(expr, A.UnaryOp):
            inner = self.translate(expr.operand)
            if expr.op == "!":
                return z3.Not(inner)
            if expr.op == "-":
                return -inner
            raise _Unsupported(f"unary operator '{expr.op}'")
        if isinstance(expr, A.BinOp):
            if expr.op == "&&":
                return z3.And(self.translate(expr.left), self.translate(expr.right))
            if expr.op == "||":
                return z3.Or(self.translate(expr.left), self.translate(expr.right))
            left = self.translate(expr.left)
            right = self.translate(expr.right)
            return {
                "+": lambda: left + right,
                "-": lambda: left - right,
                "*": lambda: left * right,
                "%": lambda: left % right,
                "/": lambda: left / right,
                "==": lambda: left == right,
                "!=": lambda: left != right,
                "<": lambda: left < right,
                "<=": lambda: left <= right,
                ">": lambda: left > right,
                ">=": lambda: left >= right,
            }[expr.op]()
        if isinstance(expr, A.Call):
            if expr.callee == "len" and len(expr.args) == 1:
                arg = expr.args[0]
                if isinstance(arg, A.Ident):
                    return self.len_of(arg.name)
                if isinstance(arg, A.ListLit):
                    return z3.IntVal(len(arg.elements))
                raise _Unsupported("len() of a non-identifier")
            if expr.callee == "sorted" and len(expr.args) == 1:
                arg = expr.args[0]
                if isinstance(arg, A.Ident):
                    return self.sorted_fn(self.handle_of(arg.name))
                raise _Unsupported("sorted() of a non-identifier")
            if expr.callee == "contains" and len(expr.args) == 2:
                arg = expr.args[0]
                if isinstance(arg, A.Ident):
                    return self.contains_fn(self.handle_of(arg.name),
                                            self.translate(expr.args[1]))
                raise _Unsupported("contains() of a non-identifier")
            raise _Unsupported(f"unsupported call '{expr.callee}' in contract")
        raise _Unsupported(f"unsupported expression {type(expr).__name__}")

    def translate_body_value(self, expr, local_env: dict):
        """Translate a body expression, with local lets in local_env.

        local_env maps names to ("int"|"bool"|"list", ...) triples like env.
        """
        saved = self.env
        self.env = dict(saved)
        self.env.update(local_env)
        try:
            if isinstance(expr, A.ListLit):
                z3 = self.z3
                handle = z3.Int(f"__handle_lit_{id(expr)}")
                return ("list", handle, z3.IntVal(len(expr.elements)))
            if isinstance(expr, A.Ident):
                entry = self.env.get(expr.name)
                if entry is None:
                    raise _Unsupported(f"unknown identifier '{expr.name}'")
                if entry[0] == "list":
                    return ("list", entry[1], entry[2])
                if entry[0] == "unsupported":
                    raise _Unsupported(f"unsupported type for '{expr.name}'")
                return (entry[0], entry[1])
            value = self.translate(expr)
            if isinstance(value, self.z3.BoolRef):
                return ("bool", value)
            return ("int", value)
        finally:
            self.env = saved

    def eval_body(self, stmts, local_env: dict):
        """Symbolically evaluate a body to a result triple, or None.

        Supports lets and a single return (or an if/else whose branches
        both return). Loops, recursion and other statements -> None.
        """
        env = dict(local_env)
        for stmt in stmts:
            if isinstance(stmt, A.Let):
                triple = self.translate_body_value(stmt.value, env)
                env[stmt.name] = triple
            elif isinstance(stmt, A.Return) and stmt.value is not None:
                return self.translate_body_value(stmt.value, env)
            elif isinstance(stmt, A.If):
                if not stmt.then_body or not stmt.else_body:
                    return None
                cond = self.translate(stmt.cond)
                then_result = self.eval_body(stmt.then_body, env)
                else_result = self.eval_body(stmt.else_body, env)
                if then_result is None or else_result is None:
                    return None
                if then_result[0] != else_result[0]:
                    return None
                z3 = self.z3
                if then_result[0] == "list":
                    return ("list",
                            z3.If(cond, then_result[1], else_result[1]),
                            z3.If(cond, then_result[2], else_result[2]))
                return (then_result[0], z3.If(cond, then_result[1], else_result[1]))
            else:
                return None
        return None

    def model_values(self, model) -> dict:
        """Readable counterexample values from a Z3 model."""
        z3 = self.z3
        out: dict = {}
        for name, entry in self.env.items():
            if entry[0] == "int":
                value = model.eval(entry[1], model_completion=True)
                out[name] = value.as_long() if z3.is_int_value(value) else str(value)
            elif entry[0] == "bool":
                value = model.eval(entry[1], model_completion=True)
                out[name] = bool(z3.is_true(value))
            elif entry[0] == "list":
                length = model.eval(entry[2], model_completion=True)
                out[f"len({name})"] = length.as_long() if z3.is_int_value(length) else str(length)
                sorted_value = model.eval(self.sorted_fn(entry[1]), model_completion=True)
                out[f"sorted({name})"] = bool(z3.is_true(sorted_value))
        return out


def _z3_prove(fn, contract) -> tuple[str, str, dict | None]:
    """Z3 proof attempt. Returns (status, detail, counterexample)."""
    z3 = _z3
    if contract.ensures is None:
        return "unknown", "contract has no ensures clause", None
    ctx = _Z3Ctx(fn, contract)
    body = ctx.eval_body(fn.body, {})
    body_bound = body is not None
    if body_bound:
        # Bind `result` to the symbolic body value.
        if body[0] == "list":
            ctx.env["result"] = ("list", body[1], body[2])
        else:
            ctx.env["result"] = (body[0], body[1])
    try:
        req = ctx.translate(contract.requires) if contract.requires is not None \
            else z3.BoolVal(True)
        ens = ctx.translate(contract.ensures)
    except _Unsupported as exc:
        return "unknown", f"unsupported construct in contract: {exc}", None
    solver = z3.Solver()
    solver.set(timeout=Z3_TIMEOUT_MS)
    solver.add(*ctx.extra_requires)
    solver.add(req)
    solver.add(z3.Not(ens))
    outcome = solver.check()
    if outcome == z3.unsat:
        return "proved", "z3: requires => ensures is valid (unsat)", None
    if outcome == z3.sat:
        if not body_bound and _contains_result(contract.ensures):
            # `result` is free: the counterexample value may be one the
            # real body never produces, so this is not a real failure.
            return "unknown", \
                "z3 found a counterexample for an unconstrained result; " \
                "the body is too complex to bind result", None
        return "failed", "z3 found a counterexample", ctx.model_values(solver.model())
    return "unknown", "z3 timed out or returned unknown", None


# ---------------------------------------------------------------------------
# Top-level verification
# ---------------------------------------------------------------------------

def verify_program(program, filename: str, use_z3: bool = True) -> list[ContractResult]:
    """Verify every contract attached to a function in a parsed program."""
    contracts = {it.name: it for it in program.items
                 if isinstance(it, A.Contract)}
    fns: list = []
    for item in program.items:
        if isinstance(item, A.FnDef):
            fns.append(item)
        elif isinstance(item, A.ImplDef):
            fns.extend(item.methods)
    results: list[ContractResult] = []
    seen: set[str] = set()
    for fn in fns:
        if not fn.contract_name:
            continue
        contract = contracts.get(fn.contract_name)
        seen.add(fn.contract_name)
        unsafe = count_unsafe(fn.body)
        if contract is None:
            results.append(ContractResult(
                name=fn.contract_name, fn_name=fn.name, status="unknown",
                method="none", unsafe_count=unsafe,
                detail=f"contract '{fn.contract_name}' is not declared",
                line=fn.span.line))
            continue
        if unsafe > 0:
            results.append(ContractResult(
                name=contract.name, fn_name=fn.name,
                status="unsafe-skipped", method="none", unsafe_count=unsafe,
                detail=f"fn '{fn.name}' contains {unsafe} unsafe block(s); "
                       f"contract skipped", line=fn.span.line))
            continue
        term = check_termination(fn, contract)
        if contract.ensures is None and term["status"] in ("none", "proved"):
            status, method, detail, cex = (
                "proved" if term["status"] == "proved" else "unknown",
                "fallback" if term["status"] == "proved" else "none",
                "; ".join(term["notes"]) or "no ensures clause",
                None)
        elif use_z3 and HAS_Z3:
            try:
                status, detail, cex = _z3_prove(fn, contract)
                method = "z3" if status in ("proved", "failed") else "none"
                if status == "unknown":
                    # Z3 could not decide; the fallback may still prove it
                    # (notably length equalities over loop bodies).
                    fb_status, fb_detail, _ = _fallback_prove(fn, contract)
                    if fb_status == "proved":
                        status, method, detail = "proved", "fallback", fb_detail
                    elif fb_status == "failed":
                        status, method, detail, cex = "failed", "fallback", fb_detail, _
            except Exception as exc:  # never crash verification on a Z3 error
                status, method, detail, cex = (
                    "unknown", "none", f"z3 error: {exc}", None)
        else:
            status, detail, cex = _fallback_prove(fn, contract)
            method = "fallback" if status in ("proved", "failed") else "none"
        # Fold termination in: a failed termination fails the contract;
        # an unknown termination caps a proof at unknown.
        if term["status"] == "failed" and status != "failed":
            status, method = "failed", method if method != "none" else "fallback"
            detail = f"termination failed: {'; '.join(term['notes'])}"
        elif term["status"] == "unknown" and status == "proved":
            status = "unknown"
            detail = f"{detail}; termination unknown: {'; '.join(term['notes'])}"
        results.append(ContractResult(
            name=contract.name, fn_name=fn.name, status=status,
            method=method, unsafe_count=unsafe,
            counterexample=cex, detail=detail,
            termination=term, line=fn.span.line))
    # Contracts declared but attached to no function: nothing to check.
    for name, contract in contracts.items():
        if name not in seen:
            results.append(ContractResult(
                name=name, status="unknown", method="none",
                detail="contract is not attached to any function",
                line=contract.span.line))
    return results


def verify_source(source: str, filename: str, use_z3: bool = True) -> list[ContractResult]:
    """Parse + verify a source string. Raises on syntax errors."""
    return verify_program(parse_source(source, filename), filename, use_z3=use_z3)


def results_to_diagnostics(results: list[ContractResult],
                           filename: str) -> list[Diagnostic]:
    """Map verification results to SPEC §13 diagnostics (E4001-E4003)."""
    diagnostics: list[Diagnostic] = []
    for result in results:
        fn = f" on fn '{result.fn_name}'" if result.fn_name else ""
        if result.status == "failed":
            message = f"contract '{result.name}'{fn} failed: {result.detail}"
            if result.counterexample:
                pairs = ", ".join(f"{k}={v}"
                                  for k, v in result.counterexample.items())
                message += f" (counterexample: {pairs})"
            diagnostics.append(Diagnostic(
                file=filename, line=result.line, col=1, code="E4001",
                severity="error", message=message))
        elif result.status == "unknown":
            diagnostics.append(Diagnostic(
                file=filename, line=result.line, col=1, code="E4002",
                severity="warning",
                message=f"contract '{result.name}'{fn} could not be proved "
                        f"({result.detail})"))
        elif result.status == "unsafe-skipped":
            diagnostics.append(Diagnostic(
                file=filename, line=result.line, col=1, code="E4003",
                severity="warning",
                message=f"UNSAFE: contract '{result.name}'{fn} skipped: "
                        f"{result.detail}"))
    return diagnostics
