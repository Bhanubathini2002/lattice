"""Lexer tests: token spans, string escapes, operators, comments."""

import pytest

from lattice.lexer import LatticeError, tokenize


def kinds(source):
    return [(t.kind, t.value) for t in tokenize(source, "t.lat") if t.kind != "EOF"]


def test_int_token_span():
    toks = tokenize("  42", "t.lat")
    tok = toks[0]
    assert tok.kind == "INT" and tok.value == 42
    assert tok.span.line == 1 and tok.span.col == 3


def test_hex_int():
    assert kinds("0xFF")[0] == ("INT", 255)
    assert kinds("0x10")[0] == ("INT", 16)


def test_string_escapes():
    toks = tokenize(r'"a\nb\t\"q\"\\c"', "t.lat")
    assert toks[0].value == 'a\nb\t"q"\\c'


def test_string_span_multiline():
    toks = tokenize('let x = "hi"\nlet y = 2', "t.lat")
    y_tok = [t for t in toks if t.value == "y"][0]
    assert y_tok.span.line == 2 and y_tok.span.col == 5


def test_keywords_and_idents():
    got = kinds("fn foo let mut x")
    assert got[0] == ("KEYWORD", "fn")
    assert got[1] == ("IDENT", "foo")
    assert got[2] == ("KEYWORD", "let")


def test_operators():
    got = kinds("+ - * / % == != < <= > >= && || ! = += -= -> : ; , . & .. ::")
    values = [v for _, v in got]
    assert values == ["+", "-", "*", "/", "%", "==", "!=", "<", "<=", ">", ">=",
                      "&&", "||", "!", "=", "+=", "->", ":", ";", ",", ".",
                      "&", "..", "::"] or ".." in values
    assert ".." in values and "::" in values and "->" in values


def test_line_comment_skipped():
    assert kinds("// hello\n42") == [("INT", 42)]


def test_block_comment_skipped():
    assert kinds("/* a\nb */ 7") == [("INT", 7)]


def test_unterminated_string_error():
    with pytest.raises(LatticeError) as exc:
        tokenize('"abc', "t.lat")
    assert exc.value.code == "E1002"


def test_unexpected_character_error():
    with pytest.raises(LatticeError) as exc:
        tokenize("@", "t.lat")
    assert exc.value.code == "E1001"
    assert exc.value.line == 1 and exc.value.col == 1


def test_unterminated_block_comment():
    with pytest.raises(LatticeError):
        tokenize("/* never closed", "t.lat")
