"""Python fallback implementations for the Lattice stdlib (SPEC §14).

Original work by SLRB Labs. The ``.lat`` sources in ``stdlib/`` are the
source of truth for contracts; this module is what the interpreter (and
the checkers, for signatures/effects) resolve ``std::*`` calls to.

``BUILTINS`` maps a qualified Lattice name to a record::

    {"params": [...], "ret": "...", "effects": [...], "fn": callable}

Parameter/return types use Lattice type strings; ``T``/``K``/``V`` are
type variables the checker substitutes, ``Any`` matches anything.
Values use the interpreter's representation: ``Option`` is
``("Some", v)`` or ``None``, ``Result`` is ``("Ok", v)`` / ``("Err", e)``.
"""

from __future__ import annotations

import hashlib
import json
import zlib

UINT64_MAX = 2**64 - 1


# ---------------------------------------------------------------------------
# value conversion helpers (Lattice values <-> JSON)
# ---------------------------------------------------------------------------

def to_jsonable(value):
    """Convert a Lattice value into something json.dumps accepts."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, tuple) and len(value) == 2 and value[0] in ("Some", "Ok"):
        return to_jsonable(value[1])
    if isinstance(value, tuple) and len(value) == 2 and value[0] == "Err":
        return {"Err": to_jsonable(value[1])}
    if isinstance(value, tuple):  # enum value (Variant, args)
        return {"variant": value[0],
                "args": [to_jsonable(a) for a in value[1]]}
    if isinstance(value, list):
        return [to_jsonable(v) for v in value]
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k == "__struct__":
                continue
            out[str(k)] = to_jsonable(v)
        if "__struct__" in value:
            out["__struct__"] = value["__struct__"]
        return out
    return value


# ---------------------------------------------------------------------------
# implementations
# ---------------------------------------------------------------------------

def sha256_hex(s: str) -> str:
    return hashlib.sha256(str(s).encode("utf-8")).hexdigest()


def sort_ints(xs: list) -> list:
    return sorted(xs)


def sort_strs(xs: list) -> list:
    return sorted(xs)


def json_encode(value) -> str:
    return json.dumps(to_jsonable(value))


def json_decode(s: str):
    return json.loads(str(s))


def crc32(s: str) -> int:
    return zlib.crc32(str(s).encode("utf-8"))


def map_get(m: dict, key):
    if key in m:
        return ("Some", m[key])
    return None


def map_set(m: dict, key, value):
    m[key] = value
    return None


def map_contains(m: dict, key) -> bool:
    return key in m


BUILTINS: dict[str, dict] = {
    "std::sha256::hex": {
        "params": ["Str"], "ret": "Str", "effects": [],
        "fn": sha256_hex,
    },
    "std::sort::sort_ints": {
        "params": ["List[Int]"], "ret": "List[Int]", "effects": ["alloc"],
        "fn": sort_ints,
    },
    "std::sort::sort_strs": {
        "params": ["List[Str]"], "ret": "List[Str]", "effects": ["alloc"],
        "fn": sort_strs,
    },
    "std::json::encode": {
        "params": ["Any"], "ret": "Str", "effects": [],
        "fn": json_encode,
    },
    "std::json::decode": {
        "params": ["Str"], "ret": "Any", "effects": [],
        "fn": json_decode,
    },
    "std::crc32::crc32": {
        "params": ["Str"], "ret": "UInt64", "effects": [],
        "fn": crc32,
    },
    "std::map::get": {
        "params": ["Map[K, V]", "K"], "ret": "Option[V]", "effects": [],
        "fn": map_get,
    },
    "std::map::set": {
        "params": ["Map[K, V]", "K", "V"], "ret": "()", "effects": ["alloc"],
        "fn": map_set,
    },
    "std::map::contains": {
        "params": ["Map[K, V]", "K"], "ret": "Bool", "effects": [],
        "fn": map_contains,
    },
}

# stdlib module names the checker accepts in `use std::<module>;`
STD_MODULES = {"sort", "sha256", "json", "crc32", "map", "slice", "str",
               "http", "bytebuffer"}
