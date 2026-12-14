"""Checks namespace end comments against brace structure derived independently
of clang-format: the input is lexed, configured Macros are expanded once, and
braces are matched on the expanded token stream.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from ..lexer import Kind, Token, is_wrapped_continuation, lex, strip_directives
from ..model import Finding, RunResult
from . import Context, abstain
from .format_off import _MARKER

_END_COMMENT = re.compile(r"^/[/*]\s*(?:end\s+(?:of\s+)?)?(anonymous\s+|unnamed\s+)?namespace\b\s*(.*?)\.?\s*(?:\*/)?$", re.I | re.S)
_CONDITIONAL_OPEN = {"if", "ifdef", "ifndef"}
_CONDITIONAL_BRANCH = {"else", "elif", "elifdef", "elifndef"}


class Origin(Enum):
    SOURCE = "source"
    ARGUMENT = "argument"
    EXPANSION = "expansion"


@dataclass(frozen=True)
class Expanded:
    text: str
    kind: Kind
    origin: Origin

    @property
    def literal(self) -> bool:
        return self.origin is not Origin.EXPANSION


@dataclass(frozen=True)
class Macro:
    parameters: tuple[str, ...] | None
    body: tuple[Token, ...]


@dataclass
class Frame:
    name: str | None
    is_namespace: bool
    ambiguous_name: bool
    opened_literally: bool
    statements: int = 0
    contains_macro: bool = False


@dataclass(frozen=True)
class Closer:
    """What a literal closing brace ends, in source order."""

    is_namespace: bool
    name: str | None
    ambiguous_name: bool
    minimum_lines: int
    line_count_known: bool


@dataclass
class Structure:
    closers: list[Closer] = field(default_factory=list)
    abstain_reason: str | None = None


def parse_macros(definitions: list[str]) -> dict[str, Macro] | None:
    """Returns None when a name is defined more than once: clang-format picks
    among such definitions by argument count, which expand() does not model."""
    macros: dict[str, Macro] = {}
    for definition in definitions:
        head, _, body = definition.partition("=")
        head = head.strip()
        parameters = None
        if "(" in head:
            name, _, rest = head.partition("(")
            parameters = tuple(p.strip() for p in rest.rstrip(")").split(",") if p.strip())
        else:
            name = head
        if name.strip() in macros:
            return None
        macros[name.strip()] = Macro(parameters, tuple(lex(body)))
    return macros


def expand(tokens: list[Token], macros: dict[str, Macro]) -> list[Expanded]:
    result: list[Expanded] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        macro = macros.get(token.text) if token.kind is Kind.IDENT else None
        if macro is None:
            result.append(Expanded(token.text, token.kind, Origin.SOURCE))
            index += 1
            continue
        if macro.parameters is None:
            result.extend(Expanded(t.text, t.kind, Origin.EXPANSION) for t in macro.body)
            index += 1
            continue
        if index + 1 >= len(tokens) or tokens[index + 1].text != "(":
            result.append(Expanded(token.text, token.kind, Origin.SOURCE))
            index += 1
            continue
        arguments: list[list[Token]] = [[]]
        depth = 0
        cursor = index + 1
        while cursor < len(tokens):
            text = tokens[cursor].text
            if text == "(":
                depth += 1
                if depth > 1:
                    arguments[-1].append(tokens[cursor])
            elif text == ")":
                depth -= 1
                if depth == 0:
                    break
                arguments[-1].append(tokens[cursor])
            elif text == "," and depth == 1:
                arguments.append([])
            else:
                arguments[-1].append(tokens[cursor])
            cursor += 1
        bound = dict(zip(macro.parameters, arguments))
        for body_token in macro.body:
            if body_token.kind is Kind.IDENT and body_token.text in bound:
                result.extend(Expanded(t.text, t.kind, Origin.ARGUMENT) for t in bound[body_token.text])
            else:
                result.append(Expanded(body_token.text, body_token.kind, Origin.EXPANSION))
        index = cursor + 1
    return result


def _conditional_branches_balanced(tokens: list[Token]) -> bool:
    counters: list[int] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.kind is Kind.PP_BEGIN:
            keyword = tokens[index + 1].text if index + 1 < len(tokens) and tokens[index + 1].kind is Kind.IDENT else ""
            if keyword in _CONDITIONAL_OPEN:
                counters.append(0)
            elif keyword in _CONDITIONAL_BRANCH:
                if not counters or counters[-1] != 0:
                    return False
            elif keyword == "endif":
                if not counters or counters.pop() != 0:
                    return False
            while index < len(tokens) and tokens[index].kind is not Kind.PP_END:
                index += 1
        elif counters and token.kind is Kind.PUNCT and token.text in "{}":
            counters[-1] += 1 if token.text == "{" else -1
        index += 1
    return not counters


def _describe_opener(head: list[Expanded], namespace_macros: set[str]) -> tuple[bool, str | None, bool]:
    macro_at = next((i for i, item in enumerate(head) if item.text in namespace_macros), None)
    if macro_at is not None and macro_at + 1 < len(head) and head[macro_at + 1].text == "(":
        argument = []
        for item in head[macro_at + 2 :]:
            if item.text in (",", ")"):
                break
            argument.append(item.text)
        return True, f"{head[macro_at].text}({''.join(argument)})", False
    depth = 0
    keywords = []
    for position, item in enumerate(head):
        if item.kind is Kind.PUNCT and item.text in "()":
            depth += 1 if item.text == "(" else -1
        elif depth == 0 and item.kind is Kind.IDENT and item.text == "namespace":
            keywords.append(position)
    if not keywords or (keywords[-1] > 0 and head[keywords[-1] - 1].text == "using"):
        return False, None, False
    if len(keywords) > 1:
        return True, None, True
    keyword_at = keywords[0]
    head = head[keyword_at:]
    rest = head[1:]
    ambiguous = any(a.kind is Kind.IDENT and b.kind is Kind.IDENT and "inline" not in (a.text, b.text) for a, b in zip(rest, rest[1:]))
    ambiguous = ambiguous or any(item.text in "[]()" for item in rest if item.kind is Kind.PUNCT)
    return True, "".join(item.text for item in rest), ambiguous


_NESTED_BLOCK_LINES = 2
"""A nested block occupies at least its opening and its closing line."""


def analyze_structure(text: str, macros: dict[str, Macro], namespace_macros: set[str]) -> Structure:
    all_tokens = [t for t in lex(text) if t.kind is not Kind.COMMENT]
    if not _conditional_branches_balanced(all_tokens):
        return Structure(abstain_reason="conditional-branch-braces-unbalanced")
    stream = expand(strip_directives(all_tokens), macros)
    structure = Structure()
    stack: list[Frame] = []
    statement_start = 0
    for index, item in enumerate(stream):
        if stack and item.origin is not Origin.SOURCE:
            stack[-1].contains_macro = True
        if item.kind is not Kind.PUNCT:
            continue
        if item.text == "{":
            is_namespace, name, ambiguous = _describe_opener(stream[statement_start:index], namespace_macros)
            stack.append(Frame(name, is_namespace, ambiguous, item.literal))
            statement_start = index + 1
        elif item.text == "}":
            if not stack:
                return Structure(abstain_reason="unbalanced-braces")
            frame = stack.pop()
            following = stream[index + 1].text if index + 1 < len(stream) else ""
            if stack and item.origin is Origin.SOURCE and following not in (";", ",", ")"):
                stack[-1].statements += _NESTED_BLOCK_LINES
            if item.literal:
                structure.closers.append(
                    Closer(frame.is_namespace, frame.name, frame.ambiguous_name, frame.statements, not frame.contains_macro)
                )
            statement_start = index + 1
        elif item.text == ";":
            if stack and item.origin is Origin.SOURCE:
                stack[-1].statements += 1
            statement_start = index + 1
    if stack:
        return Structure(abstain_reason="unbalanced-braces")
    return structure


@dataclass(frozen=True)
class BraceComment:
    comment: str | None
    unwrapped_comment: str | None
    line: int
    offset: int
    adjacent_to_next: bool


def brace_comments(text: str) -> list[BraceComment]:
    tokens = strip_directives(lex(text))
    result = []
    for index, token in enumerate(tokens):
        if token.kind is not Kind.PUNCT or token.text != "}":
            continue
        cursor = index + 1
        end_line = token.line
        if cursor < len(tokens) and tokens[cursor].text == ";" and tokens[cursor].line == token.line:
            cursor += 1
        comment = None
        unwrapped = None
        if cursor < len(tokens) and tokens[cursor].kind is Kind.COMMENT and tokens[cursor].line == end_line:
            first = previous = tokens[cursor]
            comment = unwrapped = first.text
            while cursor + 1 < len(tokens) and is_wrapped_continuation(text, first, previous, tokens[cursor + 1]):
                cursor += 1
                previous = tokens[cursor]
                unwrapped += " " + previous.text[2:].strip()
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        adjacent = following is not None and following.text == "}" and following.line == token.line
        result.append(BraceComment(comment, unwrapped, token.line, token.start, adjacent))
    return result


def _in_disabled_region(text: str, offset: int) -> bool:
    disabled = False
    for marker in _MARKER.finditer(text):
        if marker.start() > offset:
            break
        disabled = marker.group(1) == "off"
    return disabled


def _comment_name(comment: str, namespace_macros: set[str]) -> tuple[bool, str | None]:
    flat = re.sub(r"\s+", "", comment)
    for macro in namespace_macros:
        if flat.startswith("//" + macro + "("):
            return True, flat[2:]
    match = _END_COMMENT.match(comment)
    if not match:
        return False, None
    return True, "" if match.group(1) else re.sub(r"\s+", "", match.group(2))


class NamespaceCommentOracle:
    name = "namespace-end-comments"
    needs_successful_run = True

    def check(self, context: Context, result: RunResult) -> list[Finding]:
        config = context.config
        if config.get("Language", "Cpp") not in ("Cpp", "C"):
            return [abstain(self.name, "language-not-cpp")]
        if config.get("InsertBraces") or config.get("RemoveBracesLLVM"):
            return [abstain(self.name, "style-edits-braces")]
        macros = parse_macros(list(config.get("Macros") or []))
        if macros is None:
            return [abstain(self.name, "macros-overloaded-by-arity")]
        namespace_macros = set(config.get("NamespaceMacros") or [])
        structure = analyze_structure(context.case.text, macros, namespace_macros)
        if structure.abstain_reason:
            return [abstain(self.name, structure.abstain_reason)]
        before = brace_comments(context.case.text)
        after = brace_comments(result.output)
        if not (len(before) == len(after) == len(structure.closers)):
            return [abstain(self.name, "brace-count-mismatch")]

        fixes_comments = bool(config.get("FixNamespaceComments"))
        short_lines = int(config.get("ShortNamespaceLines", 1))
        counts: dict[str, int] = {}
        details: dict[str, str] = {}

        def report(kind: str, index: int) -> None:
            counts[kind] = counts.get(kind, 0) + 1
            if kind in details:
                return
            closer = structure.closers[index]
            closes = f"namespace {closer.name!r}" if closer.is_namespace else "a non-namespace block"
            details[kind] = (
                f"output line {after[index].line}: closes {closes}, "
                f"comment {after[index].comment!r}, input comment {before[index].comment!r}"
            )

        index = 0
        while index < len(after):
            group_end = index
            while after[group_end].adjacent_to_next and group_end + 1 < len(after):
                group_end += 1
            if group_end > index:
                required = fixes_comments and not _in_disabled_region(result.output, after[group_end].offset)
                self._check_group(
                    structure.closers[index : group_end + 1], after[group_end], before[group_end], namespace_macros, required, short_lines, report, group_end
                )
                index = group_end + 1
                continue
            closer, new, old = structure.closers[index], after[index], before[index]
            is_end_comment, name = _comment_name(new.comment, namespace_macros) if new.comment else (False, None)
            if is_end_comment and name != closer.name and new.unwrapped_comment != new.comment:
                name = _comment_name(new.unwrapped_comment, namespace_macros)[1]
            unchanged = new.comment == old.comment
            if not closer.is_namespace:
                if is_end_comment and not unchanged:
                    report("end-comment-on-non-namespace-brace", index)
            elif new.comment is None:
                required = fixes_comments and closer.line_count_known and closer.minimum_lines > short_lines
                if required and not _in_disabled_region(result.output, new.offset):
                    report("end-comment-missing", index)
            elif is_end_comment and not closer.ambiguous_name and name != closer.name:
                if not unchanged:
                    report("end-comment-wrong-name", index)
                elif fixes_comments and not _in_disabled_region(result.output, new.offset):
                    report("end-comment-not-corrected", index)
            index += 1
        return [Finding(self.name, kind, details[kind], count=count) for kind, count in counts.items()]

    @staticmethod
    def _check_group(closers, last: BraceComment, last_before: BraceComment, namespace_macros, fixes_comments, short_lines, report, index) -> None:
        """Closers sharing a line carry one comment, on the last brace, naming
        every namespace they close. clang-format measures such a group from the
        outermost opening line: each inner opening line counts, the joined
        closing braces do not."""
        if not all(c.is_namespace for c in closers):
            if last.comment and _comment_name(last.comment, namespace_macros)[0] and last.comment != last_before.comment:
                report("end-comment-on-non-namespace-brace", index)
            return
        if last.comment is None:
            innermost, enclosing = closers[0], closers[1:]
            directly_nested = all(c.minimum_lines == _NESTED_BLOCK_LINES for c in enclosing)
            measurable = directly_nested and all(c.line_count_known for c in closers)
            if fixes_comments and measurable and len(enclosing) + innermost.minimum_lines > short_lines:
                report("end-comment-missing", index)
            return
        if any(c.ambiguous_name or not c.name for c in closers):
            return
        is_end_comment, name = _comment_name(last.comment, namespace_macros)
        expected = "::".join(c.name for c in reversed(closers))
        if is_end_comment and name != expected and last.unwrapped_comment != last.comment:
            name = _comment_name(last.unwrapped_comment, namespace_macros)[1]
        if not is_end_comment or name == expected:
            return
        if last.comment != last_before.comment:
            report("end-comment-wrong-name", index)
        elif fixes_comments:
            report("end-comment-not-corrected", index)
