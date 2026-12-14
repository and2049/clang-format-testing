"""A whitespace-insensitive C++ lexer that is independent of clang-format.

Punctuation is emitted one character at a time so that `>>` and `> >` compare
equal. Preprocessor directives are bracketed by PP_BEGIN and PP_END tokens.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Kind(Enum):
    IDENT = "ident"
    NUMBER = "number"
    STRING = "string"
    CHAR = "char"
    PUNCT = "punct"
    COMMENT = "comment"
    PP_BEGIN = "pp_begin"
    PP_END = "pp_end"


@dataclass(frozen=True)
class Token:
    kind: Kind
    text: str
    start: int
    end: int
    line: int


_RAW_STRING = re.compile(r'(?:u8|u|U|L)?R"([^()\\\s]{0,16})\(')
_TOKEN = re.compile(
    r"""(?P<line_comment>//(?:[^\r\n\\]|\\[^\r\n]|\\\r?\n)*)
      |(?P<block_comment>/\*.*?(?:\*/|\Z))
      |(?P<string>(?:u8|u|U|L)?"(?:[^"\\\n]|\\\r?\n|\\.)*")
      |(?P<char>(?:u8|u|U|L)?'(?:[^'\\\n]|\\.)+')
      |(?P<number>\.?\d(?:[eEpP][+-]|[\w.']|)*)
      |(?P<ident>[A-Za-z_$][\w$]*)
      |(?P<punct>[^\s\w])""",
    re.S | re.X,
)
_KINDS = {
    "line_comment": Kind.COMMENT,
    "block_comment": Kind.COMMENT,
    "string": Kind.STRING,
    "char": Kind.CHAR,
    "number": Kind.NUMBER,
    "ident": Kind.IDENT,
    "punct": Kind.PUNCT,
}


def lex(text: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    line = 1
    in_directive = False
    at_line_start = True
    length = len(text)
    while pos < length:
        ch = text[pos]
        if ch == "\\" and text.startswith("\\\n", pos):
            pos += 2
            line += 1
            continue
        if ch == "\\" and text.startswith("\\\r\n", pos):
            pos += 3
            line += 1
            continue
        if ch == "\n":
            if in_directive:
                tokens.append(Token(Kind.PP_END, "", pos, pos, line))
                in_directive = False
            pos += 1
            line += 1
            at_line_start = True
            continue
        if ch.isspace():
            pos += 1
            continue
        if ch == "#" and at_line_start and not in_directive:
            tokens.append(Token(Kind.PP_BEGIN, "#", pos, pos + 1, line))
            in_directive = True
            at_line_start = False
            pos += 1
            continue
        at_line_start = False
        raw = _RAW_STRING.match(text, pos)
        if raw:
            terminator = ")" + raw.group(1) + '"'
            close = text.find(terminator, raw.end())
            end = length if close < 0 else close + len(terminator)
            tokens.append(Token(Kind.STRING, text[pos:end], pos, end, line))
            line += text.count("\n", pos, end)
            pos = end
            continue
        match = _TOKEN.match(text, pos)
        assert match is not None
        kind = _KINDS[match.lastgroup or "punct"]
        end = match.end()
        tokens.append(Token(kind, match.group(), pos, end, line))
        line += text.count("\n", pos, end)
        pos = end
    if in_directive:
        tokens.append(Token(Kind.PP_END, "", length, length, line))
    return tokens


def code_tokens(tokens: list[Token]) -> list[Token]:
    return [t for t in tokens if t.kind is not Kind.COMMENT]


def strip_directives(tokens: list[Token]) -> list[Token]:
    result = []
    depth = 0
    for token in tokens:
        if token.kind is Kind.PP_BEGIN:
            depth += 1
        elif token.kind is Kind.PP_END:
            depth -= 1
        elif depth == 0:
            result.append(token)
    return result


def directives(tokens: list[Token]) -> list[list[Token]]:
    result: list[list[Token]] = []
    current: list[Token] | None = None
    for token in tokens:
        if token.kind is Kind.PP_BEGIN:
            current = []
        elif token.kind is Kind.PP_END:
            if current is not None:
                result.append(current)
            current = None
        elif current is not None and token.kind is not Kind.COMMENT:
            current.append(token)
    return result


def column(text: str, token: Token) -> int:
    return token.start - (text.rfind("\n", 0, token.start) + 1)


def is_wrapped_continuation(text: str, first: Token, previous: Token, candidate: Token) -> bool:
    """Whether candidate is a line comment directly below previous and aligned
    with first, the shape clang-format gives a trailing comment it had to wrap."""
    return (
        candidate.kind is Kind.COMMENT
        and candidate.text.startswith("//")
        and first.text.startswith("//")
        and candidate.line == previous.line + 1
        and column(text, candidate) == column(text, first)
    )
