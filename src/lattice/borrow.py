"""Flow-based borrow checker for Lattice (SPEC §8).

Original work by SLRB Labs.

Rules enforced (per function, statement by statement, in source order):

- ``Int``/``Bool``/``UInt64``/``Str`` are Copy; references are Copy.
  ``List``/``Map``/``Slice``/struct/enum values are moved on
  assignment to another variable, when passed as a (non-reference)
  fn argument, and on ``return``. Using a moved value afterwards is
  error E2001 (use-after-move).
- Borrows are created by ``&x`` / ``&mut x`` (and implicitly when a
  value is passed to a ``&T``/``&mut T`` parameter). At most one live
  ``&mut`` borrow OR any number of live ``&`` borrows of the same value
  may exist; a conflicting borrow, a direct use/mutation of a value
  while a ``&mut`` borrow of it is live, or moving a value while any
  borrow of it is live, is error E2002.
- Reborrowing through a ``let`` is allowed: ``let r2 = r`` where ``r``
  is a borrow creates a new borrow of the same root with the same kind.
- A borrow lives from its creation until its last use in the same
  block. Liveness is computed by a per-block scan: for each borrow we
  find the last statement index in the block where the borrow variable
  is mentioned. Temporary borrows (e.g. an argument ``&mut x``) live
  only for that one statement.

Approximations (documented, not hidden):
- Liveness is per-block and purely syntactic: a borrow whose variable
  is mentioned in a later statement is live until then, even if that
  mention is not a real use; a borrow passed into a nested block is
  treated as live until the end of the enclosing block scan.
- Moves inside ``if``/``while``/``for`` branches are analysed with a
  snapshot that is discarded afterwards (a value moved in only one
  branch is "maybe-moved", which this checker does not track), so
  use-after-move across branches is not caught.
- Matching a non-Copy subject does not move it (partial moves through
  patterns are not modelled).
- Index/field reads are uses, not moves.
"""

from __future__ import annotations

from .ast_nodes import (
    Assign, BinOp, BoolLit, Call, EnumLit, ExprStmt, Field, For, Ident,
    If, Index, IntLit, Let, ListLit, MapLit, Match, MatchExpr, MethodCall,
    NoneExpr, Return, SomeExpr, StrLit, StructLit, UnaryOp, UnsafeBlock,
    While,
)
from .checker import base_of, is_copy, is_mut_ref, is_ref, split_generic
from .diagnostics import Diagnostic
from .stdlib_py import BUILTINS as STD_BUILTINS

COPY_LIKE = ("Int", "Bool", "UInt64", "Str")


def _idents(node, out=None):
    """All Ident names mentioned anywhere in an AST node."""
    if out is None:
        out = []
    if node is None:
        return out
    if isinstance(node, Ident):
        out.append(node.name)
        return out
    if isinstance(node, (str, int, bool)):
        return out
    if isinstance(node, (list, tuple)):
        for item in node:
            _idents(item, out)
        return out
    if hasattr(node, "__dataclass_fields__"):
        for fname in node.__dataclass_fields__:
            if fname == "span":
                continue
            _idents(getattr(node, fname), out)
        return out
    return out


def _walk_nodes(node):
    """Yield every AST node in a subtree (dataclass nodes only)."""
    if node is None or isinstance(node, (str, int, bool)):
        return
    if isinstance(node, (list, tuple)):
        for item in node:
            yield from _walk_nodes(item)
        return
    if hasattr(node, "__dataclass_fields__"):
        yield node
        for fname in node.__dataclass_fields__:
            if fname == "span":
                continue
            yield from _walk_nodes(getattr(node, fname))


class _Borrow:
    def __init__(self, root, kind, var, created_idx, last_use_idx):
        self.root = root
        self.kind = kind  # "shared" | "mut"
        self.var = var    # variable holding the borrow (None = temporary)
        self.created_idx = created_idx
        self.last_use_idx = last_use_idx


class _State:
    def __init__(self):
        self.types: dict[str, str] = {}    # var -> type string
        self.moved: set[str] = set()       # vars definitely moved
        self.borrows: list[_Borrow] = []   # live borrows (by last_use)

    def snapshot(self):
        s = _State()
        s.types = dict(self.types)
        s.moved = set(self.moved)
        s.borrows = list(self.borrows)
        return s

    def restore(self, other: "_State"):
        self.types = dict(other.types)
        self.moved = set(other.moved)
        self.borrows = list(other.borrows)


class BorrowChecker:
    def __init__(self, program, filename: str = "<unknown>"):
        self.program = program
        self.filename = filename
        self.diagnostics: list[Diagnostic] = []
        self.fn_params: dict[str, list[tuple[str, str]]] = {}
        self.fn_ret: dict[str, str] = {}
        self.uses: list[str] = []
        self.structs: dict[str, list] = {}
        self.enums: dict[str, list] = {}

    # -- diagnostics -----------------------------------------------------
    def err(self, node, code: str, message: str):
        span = getattr(node, "span", None)
        self.diagnostics.append(Diagnostic(
            file=self.filename,
            line=span.line if span else 1,
            col=span.col if span else 1,
            code=code, severity="error", message=message))

    # -- entry -------------------------------------------------------------
    def check(self) -> list[Diagnostic]:
        for item in self.program.items:
            kind = type(item).__name__
            if kind == "Use":
                self.uses.append(item.path)
            elif kind == "StructDef":
                self.structs[item.name] = item.fields
            elif kind == "EnumDef":
                self.enums[item.name] = item.variants
            elif kind == "FnDef":
                self.fn_params[item.name] = [(p.name, p.type) for p in item.params]
                self.fn_ret[item.name] = item.ret_type or "()"
            elif kind == "ImplDef":
                for method in item.methods:
                    qname = f"{item.name}::{method.name}"
                    self.fn_params[qname] = [(p.name, p.type) for p in method.params]
                    self.fn_ret[qname] = method.ret_type or "()"
        for item in self.program.items:
            kind = type(item).__name__
            if kind == "FnDef":
                self._check_fn(item)
            elif kind == "ImplDef":
                for method in item.methods:
                    self._check_fn(method)
        return self.diagnostics

    # -- signatures ---------------------------------------------------------
    # Builtins that only borrow their arguments (never move them).
    BORROW_ONLY_BUILTINS = {"len", "print", "str", "contains", "keys",
                            "values", "sha256", "assert", "u64_to_int",
                            "int_to_u64"}

    def _callee_param_types(self, name: str):
        if name in self.fn_params:
            return [t for _, t in self.fn_params[name]]
        if name in self.BORROW_ONLY_BUILTINS:
            return None  # handled specially in _check_arg (borrow, no move)
        if name == "push":
            return ["&mut List[T]", "T"]
        if name == "pop":
            return ["&mut List[T]"]
        if name in STD_BUILTINS:
            return list(STD_BUILTINS[name]["params"])
        for use in self.uses:
            if use.startswith("std::"):
                qualified = f"{use}::{name}"
                if qualified in STD_BUILTINS:
                    return list(STD_BUILTINS[qualified]["params"])
        return None

    # -- small type inference (enough to tell Copy from moved) -------------
    def _infer(self, node, state: _State) -> str:
        if isinstance(node, IntLit):
            return "Int"
        if isinstance(node, StrLit):
            return "Str"
        if isinstance(node, BoolLit):
            return "Bool"
        if isinstance(node, Ident):
            return state.types.get(node.name, "Unknown")
        if isinstance(node, ListLit):
            if node.elements:
                return f"List[{self._infer(node.elements[0], state)}]"
            return "List[Unknown]"
        if isinstance(node, MapLit):
            if node.entries:
                k = self._infer(node.entries[0][0], state)
                v = self._infer(node.entries[0][1], state)
                return f"Map[{k}, {v}]"
            return "Map[Unknown, Unknown]"
        if isinstance(node, UnaryOp) and node.op in ("&", "&mut"):
            inner = self._infer(node.operand, state)
            return f"&mut {inner}" if node.op == "&mut" else f"&{inner}"
        if isinstance(node, UnaryOp):
            return self._infer(node.operand, state)
        if isinstance(node, BinOp):
            if node.op == "..":
                return "Range[Int]"
            if node.op in ("&&", "||", "==", "!=", "<", "<=", ">", ">="):
                return "Bool"
            return self._infer(node.left, state)
        if isinstance(node, Call):
            if node.callee == "len":
                return "Int"
            if node.callee == "str":
                return "Str"
            if node.callee in ("int_to_u64",):
                return "Result[UInt64, Str]"
            if node.callee in self.fn_ret:
                return self.fn_ret[node.callee]
            if node.callee in STD_BUILTINS:
                return STD_BUILTINS[node.callee]["ret"]
            return "Unknown"
        if isinstance(node, MethodCall):
            if node.name == "len":
                return "Int"
            if node.name == "pop":
                recv = self._infer(node.receiver, state)
                _, args = split_generic(recv)
                return args[0] if args else "Unknown"
            if node.name == "contains":
                return "Bool"
            return "Unknown"
        if isinstance(node, Field):
            recv = self._infer(node.receiver, state)
            base = base_of(recv)
            if base in self.structs:
                for fname, ftype in self.structs[base]:
                    if fname == node.name:
                        return ftype
            return "Unknown"
        if isinstance(node, Index):
            recv = self._infer(node.receiver, state)
            _, args = split_generic(recv)
            if base_of(recv) in ("List", "Slice") and args:
                return args[0]
            if base_of(recv) == "Map" and len(args) == 2:
                return args[1]
            return "Unknown"
        if isinstance(node, StructLit):
            return node.name
        if isinstance(node, EnumLit):
            return (node.enum_name or "").split("::")[-1] or "Unknown"
        if isinstance(node, SomeExpr):
            return f"Option[{self._infer(node.value, state)}]"
        if isinstance(node, NoneExpr):
            return "Option[Unknown]"
        if isinstance(node, MatchExpr):
            return "Unknown"
        return "Unknown"

    # -- liveness ------------------------------------------------------------
    def _last_use(self, stmts, var: str, created_idx: int) -> int:
        """Last statement index in this block mentioning ``var``."""
        last = created_idx
        for idx in range(created_idx, len(stmts)):
            if var in _idents(stmts[idx]):
                last = idx
        return last

    # -- borrow bookkeeping ---------------------------------------------------
    def _live_borrows(self, state: _State, root: str, idx: int):
        return [b for b in state.borrows
                if b.root == root and b.last_use_idx >= idx]

    def _check_borrow_conflict(self, state: _State, root: str, kind: str,
                               idx: int, node):
        for b in self._live_borrows(state, root, idx):
            if kind == "mut" or b.kind == "mut":
                self.err(node, "E2002",
                         f"cannot borrow '{root}' as "
                         f"{'&mut' if kind == 'mut' else '&'} while a "
                         f"{'&mut' if b.kind == 'mut' else '&'} borrow of "
                         f"'{root}' is still live")
                return

    def _add_borrow(self, state: _State, root: str, kind: str, var,
                    idx: int, stmts, node):
        self._check_borrow_conflict(state, root, kind, idx, node)
        last_use = self._last_use(stmts, var, idx) if var else idx
        state.borrows.append(_Borrow(root, kind, var, idx, last_use))

    def _check_use_of_moved(self, state: _State, names, node, skip: set | None = None,
                            idx: int | None = None):
        skip = skip or set()
        for name in names:
            if name in state.moved and name not in skip:
                self.err(node, "E2001",
                         f"use of moved value '{name}'")
            if idx is not None:
                for b in state.borrows:
                    if b.root == name and b.kind == "mut" \
                            and b.last_use_idx >= idx and b.var != name:
                        self.err(node, "E2002",
                                 f"cannot use '{name}' while a &mut borrow "
                                 f"of it is still live")
                        break

    def _call_arg_idents(self, expr) -> set[str]:
        """Ident names passed as direct arguments of a call in ``expr``.

        Those idents are the move/borrow itself, not a later use, so the
        generic use-after-move scan for the same statement must skip them.
        """
        excluded: set[str] = set()
        for node in _walk_nodes(expr):
            if isinstance(node, Call):
                for arg in node.args:
                    if isinstance(arg, Ident):
                        excluded.add(arg.name)
            elif isinstance(node, MethodCall):
                for arg in node.args:
                    if isinstance(arg, Ident):
                        excluded.add(arg.name)
        return excluded

    def _move_var(self, state: _State, name: str, idx: int, node):
        """Mark ``name`` moved; moving a borrowed value is a conflict."""
        if name in state.moved:
            return
        live = self._live_borrows(state, name, idx)
        if live:
            self.err(node, "E2002",
                     f"cannot move '{name}' while a borrow of it is still live")
            return
        state.moved.add(name)

    def _use_names(self, node, exclude_move_source=None):
        return _idents(node)

    # -- per-function ---------------------------------------------------------
    def _check_fn(self, fn):
        state = _State()
        for name, type_str in self.fn_params.get(fn.name, []):
            state.types[name] = type_str
        # Impl methods are keyed by qualified name; fall back to plain name.
        if not state.types:
            for key, params in self.fn_params.items():
                if key.endswith("::" + fn.name):
                    for name, type_str in params:
                        state.types[name] = type_str
        self._check_block(fn.body, state)

    def _check_block(self, stmts, state: _State):
        for idx, stmt in enumerate(stmts):
            self._check_stmt(stmt, idx, stmts, state)

    def _check_nested_block(self, stmts, state: _State):
        """Analyse a nested block with a snapshot; moves inside it are
        maybe-moves, so the outer state is restored afterwards."""
        saved = state.snapshot()
        self._check_block(stmts, state)
        state.restore(saved)

    def _check_stmt(self, stmt, idx: int, stmts, state: _State):
        if isinstance(stmt, Let):
            self._check_let(stmt, idx, stmts, state)
        elif isinstance(stmt, Assign):
            self._check_assign(stmt, idx, stmts, state)
        elif isinstance(stmt, If):
            self._check_use_of_moved(state, _idents(stmt.cond), stmt.cond, idx=idx)
            self._check_expr_borrows(stmt.cond, idx, stmts, state)
            self._check_nested_block(stmt.then_body, state)
            if stmt.else_body:
                self._check_nested_block(stmt.else_body, state)
        elif isinstance(stmt, While):
            self._check_use_of_moved(state, _idents(stmt.cond), stmt.cond, idx=idx)
            if stmt.decreases is not None:
                self._check_use_of_moved(state, _idents(stmt.decreases), stmt.decreases, idx=idx)
            self._check_nested_block(stmt.body, state)
        elif isinstance(stmt, For):
            self._check_use_of_moved(state, _idents(stmt.iterable), stmt.iterable, idx=idx)
            # Iterating borrows the iterable; the loop variable takes the
            # element type (a copy of the element for Copy types).
            var_type = "Unknown"
            if isinstance(stmt.iterable, BinOp) and stmt.iterable.op == "..":
                var_type = "Int"
            else:
                iter_type = self._infer(stmt.iterable, state)
                _, args = split_generic(iter_type)
                if args:
                    var_type = args[0]
            saved = state.snapshot()
            state.types[stmt.var] = var_type
            self._check_block(stmt.body, state)
            state.restore(saved)
        elif isinstance(stmt, Return):
            if stmt.value is not None:
                self._check_expr_borrows(stmt.value, idx, stmts, state)
                if isinstance(stmt.value, Ident):
                    t = state.types.get(stmt.value.name, "Unknown")
                    if not is_copy(t):
                        self._check_use_of_moved(state, [stmt.value.name], stmt.value, idx=idx)
                        self._move_var(state, stmt.value.name, idx, stmt.value)
                else:
                    excluded = self._call_arg_idents(stmt.value)
                    self._check_use_of_moved(
                        state, [n for n in _idents(stmt.value) if n not in excluded],
                        stmt.value, idx=idx)
        elif isinstance(stmt, ExprStmt):
            self._check_expr_borrows(stmt.expr, idx, stmts, state)
            self._check_call_moves(stmt.expr, idx, stmts, state)
            excluded = self._call_arg_idents(stmt.expr)
            self._check_use_of_moved(
                state, [n for n in _idents(stmt.expr) if n not in excluded],
                stmt.expr, idx=idx)
        elif isinstance(stmt, Match):
            self._check_use_of_moved(state, _idents(stmt.subject), stmt.subject, idx=idx)
            self._check_expr_borrows(stmt.subject, idx, stmts, state)
            for arm in stmt.arms:
                saved = state.snapshot()
                for b in arm.bindings:
                    state.types[b] = "Unknown"
                if arm.body_expr is not None:
                    self._check_expr_borrows(arm.body_expr, idx, stmts, state)
                    self._check_use_of_moved(state, [n for n in _idents(arm.body_expr) if n not in self._call_arg_idents(arm.body_expr)], arm.body_expr, idx=idx)
                else:
                    self._check_block(arm.body_stmts, state)
                state.restore(saved)
        elif isinstance(stmt, UnsafeBlock):
            self._check_block(stmt.body, state)

    def _check_let(self, stmt: Let, idx: int, stmts, state: _State):
        value = stmt.value
        # Reborrow: let r2 = r where r is a borrow variable.
        if isinstance(value, Ident) and is_ref(state.types.get(value.name, "")):
            src_type = state.types[value.name]
            kind = "mut" if is_mut_ref(src_type) else "shared"
            root = None
            for b in state.borrows:
                if b.var == value.name:
                    root = b.root
                    break
            if root is not None:
                # The old borrow is reborrowed: it ends when the new one ends.
                self._add_borrow(state, root, kind, stmt.name, idx, stmts, stmt)
                state.types[stmt.name] = src_type
                state.moved.discard(stmt.name)
                return
            state.types[stmt.name] = src_type
            state.moved.discard(stmt.name)
            return
        # Direct borrow creation: let r = &x / &mut x.
        if isinstance(value, UnaryOp) and value.op in ("&", "&mut") \
                and isinstance(value.operand, Ident):
            root = value.operand.name
            kind = "mut" if value.op == "&mut" else "shared"
            self._check_use_of_moved(state, [root], value.operand, idx=idx)
            self._add_borrow(state, root, kind, stmt.name, idx, stmts, stmt)
            state.types[stmt.name] = self._infer(value, state)
            state.moved.discard(stmt.name)
            return
        # General case: check borrows / moves inside the value expression.
        self._check_expr_borrows(value, idx, stmts, state)
        self._check_call_moves(value, idx, stmts, state)
        if isinstance(value, Ident):
            t = state.types.get(value.name, "Unknown")
            if not is_copy(t):
                self._check_use_of_moved(state, [value.name], value, idx=idx)
                self._move_var(state, value.name, idx, value)
            else:
                self._check_use_of_moved(state, [value.name], value, idx=idx)
        else:
            excluded = self._call_arg_idents(value)
            self._check_use_of_moved(
                state, [n for n in _idents(value) if n not in excluded],
                value, idx=idx)
        declared = stmt.type or self._infer(value, state)
        state.types[stmt.name] = declared
        state.moved.discard(stmt.name)

    def _check_assign(self, stmt: Assign, idx: int, stmts, state: _State):
        # Value side: moves / borrows.
        self._check_expr_borrows(stmt.value, idx, stmts, state)
        self._check_call_moves(stmt.value, idx, stmts, state)
        move_source = stmt.value.name if isinstance(stmt.value, Ident) else None
        if move_source is not None:
            t = state.types.get(move_source, "Unknown")
            if not is_copy(t):
                self._check_use_of_moved(state, [move_source], stmt.value, idx=idx)
                self._move_var(state, move_source, idx, stmt.value)
        else:
            self._check_use_of_moved(state, [n for n in _idents(stmt.value) if n not in self._call_arg_idents(stmt.value)], stmt.value, idx=idx)
        # Target side.
        if isinstance(stmt.target, Ident):
            name = stmt.target.name
            if any(b.root == name and b.last_use_idx >= idx for b in state.borrows):
                self.err(stmt, "E2002",
                         f"cannot assign to '{name}' while a borrow of it is live")
            state.moved.discard(name)  # assignment re-initialises the variable
            self._check_use_of_moved(state, [], stmt.target)
        elif isinstance(stmt.target, Index):
            self._check_use_of_moved(
                state, _idents(stmt.target.receiver), stmt.target.receiver)
            self._check_use_of_moved(
                state, _idents(stmt.target.index), stmt.target.index)
        elif isinstance(stmt.target, Field):
            self._check_use_of_moved(
                state, _idents(stmt.target.receiver), stmt.target.receiver)

    def _check_expr_borrows(self, expr, idx: int, stmts, state: _State):
        """Find borrow creations inside an expression (call arguments)."""
        for node in _walk_nodes(expr):
            if isinstance(node, UnaryOp) and node.op in ("&", "&mut") \
                    and isinstance(node.operand, Ident):
                root = node.operand.name
                kind = "mut" if node.op == "&mut" else "shared"
                self._check_use_of_moved(state, [root], node.operand, idx=idx)
                self._check_borrow_conflict(state, root, kind, idx, node)
                state.borrows.append(_Borrow(root, kind, None, idx, idx))

    def _check_call_moves(self, expr, idx: int, stmts, state: _State):
        """Moves caused by passing a non-Copy value to a fn call, plus
        implicit borrows when the parameter type is a reference."""
        for node in _walk_nodes(expr):
            if isinstance(node, Call):
                param_types = self._callee_param_types(node.callee)
                for i, arg in enumerate(node.args):
                    self._check_arg(arg, param_types[i] if param_types and i < len(param_types) else None,
                                    idx, stmts, state, node)
            elif isinstance(node, MethodCall):
                # Method receiver is borrowed, not moved: push/pop take it
                # as &mut, len/contains as &. Mutating while any borrow is
                # live (or reading while a &mut borrow is live) conflicts.
                if isinstance(node.receiver, Ident):
                    root = node.receiver.name
                    live = [b for b in state.borrows
                            if b.root == root and b.last_use_idx >= idx]
                    if node.name in ("push", "pop"):
                        if live:
                            self.err(node, "E2002",
                                     f"cannot call '{node.name}' on '{root}' "
                                     f"while a borrow of it is still live")
                    elif any(b.kind == "mut" for b in live):
                        self.err(node, "E2002",
                                 f"cannot use '{root}' while a &mut borrow "
                                 f"of it is still live")
                    self._check_use_of_moved(state, [root], node.receiver, idx=idx)
                for arg in node.args:
                    if isinstance(arg, Ident):
                        t = state.types.get(arg.name, "Unknown")
                        if not is_copy(t):
                            self._check_use_of_moved(state, [arg.name], arg, idx=idx)
                            self._move_var(state, arg.name, idx, arg)

    def _check_arg(self, arg, param_type, idx: int, stmts, state: _State, node):
        if isinstance(arg, Ident):
            t = state.types.get(arg.name, "Unknown")
            if param_type is None:
                # Borrow-only builtin (len/print/str/...): a shared use.
                self._check_use_of_moved(state, [arg.name], arg, idx=idx)
                return
            if is_ref(param_type):
                # Implicit borrow for the duration of the call.
                kind = "mut" if is_mut_ref(param_type) else "shared"
                self._check_use_of_moved(state, [arg.name], arg, idx=idx)
                self._check_borrow_conflict(state, arg.name, kind, idx, node)
                state.borrows.append(_Borrow(arg.name, kind, None, idx, idx))
                return
            if not is_copy(t):
                self._check_use_of_moved(state, [arg.name], arg, idx=idx)
                self._move_var(state, arg.name, idx, arg)
        elif isinstance(arg, UnaryOp) and arg.op in ("&", "&mut"):
            # Already handled by _check_expr_borrows; nothing more to do.
            return


def borrow_check_program(program, filename: str = "<unknown>") -> list[Diagnostic]:
    return BorrowChecker(program, filename).check()


def borrow_check_source(source: str, filename: str = "<unknown>") -> list[Diagnostic]:
    from .parser import parse_source

    try:
        program = parse_source(source, filename)
    except Exception:
        return []
    return borrow_check_program(program, filename)
