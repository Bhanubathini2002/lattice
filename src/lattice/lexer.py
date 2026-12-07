"""Lexer for Lattice (SPEC §2). Original work by SLRB Labs.

Produces tokens with spans. Comments: // line, /* block */.
Integers: decimal and 0x hex. Strings with \\" \\\\ \\n \\t \\r escapes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ast_nodes import Span

KEYWORDS = {
    "fn", "let", "mut", "struct", "enum", "contract", "impl", "requires",
    "ensures", "terminates", "decreases", "effects", "read", "write", "io",
    "net", "alloc", "if", "else", "while", "for", "in", "return", "match",
    "true", "false", "Some", "None", "Ok", "Err", "unsafe", "use", "pub",
    "of",
}

# Multi-char operators, longest first.
MULTI_OPS = ["..", "::", "->", "=>", "==", "!=", "<=", ">=", "&&", "||", "+=", "-="]
SINGLE_OPS = set("+-*/%<>=!;:,.&(){}[]")


class LatticeError(Exception):
    """A Lattice error with a diagnostic code and source location."""

    def __init__(self, code: str, line: int, col: int, message: str, file: str = "<unknown>"):
        super().__init__(message)
        self.code = code
        self.line = line
        self.col = col
        self.message = message
        self.file = file

    def __str__(self) -> str:
        return f"{self.file}:{self.line}:{self.col}: error[{self.code}]: {self.message}"

    def to_diagnostic(self):
        from .diagnostics import Diagnostic

        return Diagnostic(
            file=self.file, line=self.line, col=self.col,
            code=self.code, severity="error", message=self.message,
        )


@dataclass
class Token:
    kind: str  # "IDENT" | "INT" | "STRING" | "KEYWORD" | "OP" | "EOF"
    value: object
    span: Span

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Token({self.kind}, {self.value!r}, {self.span.line}:{self.span.col})"


_ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'",
    "0": "\0",
}


def tokenize(source: str, filename: str = "<unknown>") -> list[Token]:
    tokens: list[Token] = []
    i = 0
    line = 1
    col = 1
    n = len(source)

    def span_here(start_line: int, start_col: int) -> Span:
        return Span(file=filename, line=start_line, col=start_col,
                    end_line=line, end_col=col)

    def advance(k: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(k):
            if i < n and source[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        ch = source[i]

        # Whitespace.
        if ch in " \t\r\n":
            advance()
            continue

        start_line, start_col = line, col

        # Comments.
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                advance()
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            advance(2)
            closed = False
            while i < n:
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    advance(2)
                    closed = True
                    break
                advance()
            if not closed:
                raise LatticeError("E1001", start_line, start_col,
                                   "unterminated block comment", filename)
            continue

        # Strings.
        if ch == '"':
            advance()
            buf: list[str] = []
            closed = False
            while i < n:
                c = source[i]
                if c == '"':
                    advance()
                    closed = True
                    break
                if c == "\n":
                    raise LatticeError("E1002", line, col,
                                       "unterminated string literal", filename)
                if c == "\\":
                    if i + 1 >= n:
                        raise LatticeError("E1002", line, col,
                                           "unterminated string literal", filename)
                    esc = source[i + 1]
                    if esc not in _ESCAPES:
                        raise LatticeError(
                            "E1003", line, col,
                            f"unknown escape sequence '\\{esc}'", filename)
                    buf.append(_ESCAPES[esc])
                    advance(2)
                    continue
                buf.append(c)
                advance()
            if not closed:
                raise LatticeError("E1002", start_line, start_col,
                                   "unterminated string literal", filename)
            tokens.append(Token("STRING", "".join(buf), span_here(start_line, start_col)))
            continue

        # Integers: decimal and 0x hex.
        if ch.isdigit():
            j = i
            if ch == "0" and i + 1 < n and source[i + 1] in "xX":
                j = i + 2
                if j >= n or source[j] not in "0123456789abcdefABCDEF":
                    raise LatticeError("E1004", start_line, start_col,
                                       "invalid hex integer literal", filename)
                while j < n and source[j] in "0123456789abcdefABCDEF_":
                    j += 1
                text = source[i:j].replace("_", "")
                value = int(text, 16)
            else:
                while j < n and (source[j].isdigit() or source[j] == "_"):
                    j += 1
                text = source[i:j].replace("_", "")
                value = int(text, 10)
            advance(j - i)
            tokens.append(Token("INT", value, span_here(start_line, start_col)))
            continue

        # Identifiers / keywords.
        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (source[j].isalnum() or source[j] == "_"):
                j += 1
            text = source[i:j]
            advance(j - i)
            kind = "KEYWORD" if text in KEYWORDS else "IDENT"
            tokens.append(Token(kind, text, span_here(start_line, start_col)))
            continue

        # Operators / punctuation (longest match first).
        matched = False
        for op in MULTI_OPS:
            if source.startswith(op, i):
                advance(len(op))
                tokens.append(Token("OP", op, span_here(start_line, start_col)))
                matched = True
                break
        if matched:
            continue
        if ch in SINGLE_OPS:
            advance()
            tokens.append(Token("OP", ch, span_here(start_line, start_col)))
            continue

        raise LatticeError("E1001", start_line, start_col,
                           f"unexpected character {ch!r}", filename)

    tokens.append(Token("EOF", None,
                        Span(file=filename, line=line, col=col,
                             end_line=line, end_col=col)))
    return tokens
