"""Formatter tests: canonical output and idempotence."""

from pathlib import Path

from lattice.formatter import format_source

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
