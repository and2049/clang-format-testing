from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from ..lexer import Kind, Token, column, lex
from ..model import Finding, RunResult
from . import Context, abstain

_RAW_PREFIX = re.compile(r'^(?:u8|u|U|L)?R"')
_STRING_PARTS = re.compile(r'^((?:u8|u|U|L)?)"(.*)"$', re.S)
_COMMENT_NOISE = re.compile(r"(?:\\\r?\n|[\s/*])+")
_COMMENT_PREFIX = re.compile(r"^(?://[/!]?<?|/\*[*!]?<?)")


@dataclass(frozen=True)
class EditModel:
    """Which token-level edits the effective style permits."""

    sorts_includes: bool
    """Sorting also drops repeated includes, so only the set must survive."""
    sorts_using: bool
    edits_namespace_comments: bool
    dropped_punctuation: frozenset[str]
    strips_digit_separators: bool
    folds_number_case: bool
    unsupported: str | None

    @staticmethod
    def from_config(config: dict) -> "EditModel":
        sort_includes = config.get("SortIncludes")
        if isinstance(sort_includes, dict):
            sorts_includes = bool(sort_includes.get("Enabled"))
        else:
            sorts_includes = sort_includes not in (None, False, "Never")
        dropped: set[str] = set()
        if config.get("InsertBraces") or config.get("RemoveBracesLLVM"):
            dropped |= {"{", "}"}
        if config.get("RemoveParentheses", "Leave") != "Leave":
            dropped |= {"(", ")"}
        if config.get("RemoveSemicolon"):
            dropped.add(";")
        if config.get("EnumTrailingComma", "Leave") != "Leave" or config.get("InsertTrailingCommas", "None") != "None":
            dropped.add(",")
        separators = config.get("IntegerLiteralSeparator") or {}
        number_case = config.get("NumericLiteralCase") or {}
        unsupported = None
        if config.get("Language", "Cpp") not in ("Cpp", "C"):
            unsupported = "language-not-cpp"
        elif config.get("QualifierAlignment", "Leave") != "Leave":
            unsupported = "qualifier-alignment"
        return EditModel(
            sorts_includes=sorts_includes,
            sorts_using=config.get("SortUsingDeclarations", "Never") not in ("Never", False),
            edits_namespace_comments=bool(config.get("FixNamespaceComments")),
            dropped_punctuation=frozenset(dropped),
            strips_digit_separators=any(v not in (0, None) for v in separators.values()),
            folds_number_case=any(v != "Leave" for v in number_case.values()),
            unsupported=unsupported,
        )


@dataclass(frozen=True)
class Canonical:
    code: tuple[str, ...]
    includes: tuple[str, ...]
    comments: tuple[str, ...]


def _merge_strings(tokens: list[Token]) -> list[tuple[Kind, str]]:
    merged: list[tuple[Kind, str]] = []
    for index, token in enumerate(tokens):
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        if token.text == "@" and following is not None and following.kind is Kind.STRING:
            continue
        if token.kind is Kind.STRING and not _RAW_PREFIX.match(token.text) and merged and merged[-1][0] is Kind.STRING:
            previous = _STRING_PARTS.match(merged[-1][1])
            current = _STRING_PARTS.match(token.text)
            if previous and current and previous.group(1) == current.group(1) and not _RAW_PREFIX.match(merged[-1][1]):
                merged[-1] = (Kind.STRING, f'{previous.group(1)}"{previous.group(2)}{current.group(2)}"')
                continue
        merged.append((token.kind, token.text))
    return merged


def _sort_using_runs(code: list[str]) -> list[str]:
    result: list[str] = []
    run: list[tuple[str, ...]] = []
    index = 0

    def flush() -> None:
        for statement in sorted(run):
            result.extend(statement)
        run.clear()

    while index < len(code):
        if code[index] == "using" and index + 1 < len(code) and code[index + 1] != "namespace":
            end = index
            while end < len(code) and code[end] not in (";", "{", "}", "="):
                end += 1
            if end < len(code) and code[end] == ";":
                run.append(tuple(code[index : end + 1]))
                index = end + 1
                continue
        flush()
        result.append(code[index])
        index += 1
    flush()
    return result


def _continues_end_comment(text: str, closer: Token, previous: Token, candidate: Token) -> bool:
    """Whether candidate is the wrapped remainder of a comment that trails a
    closing brace. clang-format does not always align the remainder with the
    first part, so any line comment on the next line that starts to the right
    of the brace counts; a comment of its own would sit at or left of it."""
    return (
        candidate.text.startswith("//")
        and previous.text.startswith("//")
        and candidate.line == previous.line + 1
        and column(text, candidate) > column(text, closer)
    )


def canonicalize(text: str, model: EditModel) -> Canonical:
    tokens = lex(text)
    comments: list[str] = []
    code_tokens: list[Token] = []
    end_comment: tuple[Token, Token] | None = None
    for token in tokens:
        if token.kind is not Kind.COMMENT:
            code_tokens.append(token)
            end_comment = None
            continue
        if end_comment and _continues_end_comment(text, code_tokens[-1], end_comment[1], token):
            end_comment = (end_comment[0], token)
            continue
        end_comment = None
        if model.edits_namespace_comments and code_tokens:
            previous = code_tokens[-1]
            before = code_tokens[-2] if len(code_tokens) > 1 else None
            closes_block = previous.text == "}" or (previous.text == ";" and before is not None and before.text == "}")
            if closes_block and previous.line == token.line:
                end_comment = (token, token)
                continue
        comments.append(_COMMENT_NOISE.sub("", _COMMENT_PREFIX.sub("", token.text)))

    code: list[str] = []
    includes: list[str] = []
    directive: list[str] | None = None
    for kind, text_ in _merge_strings(code_tokens):
        if kind is Kind.NUMBER:
            if model.strips_digit_separators:
                text_ = text_.replace("'", "")
            if model.folds_number_case:
                text_ = text_.lower()
        if kind is Kind.PP_BEGIN:
            directive = []
            continue
        if kind is Kind.PP_END:
            assert directive is not None
            if model.sorts_includes and directive[:1] in (["include"], ["import"]):
                includes.append("".join(directive))
            else:
                code.append("#")
                code.extend(directive)
                code.append("<end-of-directive>")
            directive = None
            continue
        if directive is not None:
            directive.append(text_)
        elif not (kind is Kind.PUNCT and text_ in model.dropped_punctuation):
            code.append(text_)
    if model.sorts_using:
        code = _sort_using_runs(code)
    return Canonical(tuple(code), tuple(includes), tuple(comments))


def _first_mismatch(before: tuple[str, ...], after: tuple[str, ...]) -> tuple[str, str]:
    index = next((i for i, (a, b) in enumerate(zip(before, after)) if a != b), min(len(before), len(after)))
    window = lambda seq: " ".join(seq[max(0, index - 6) : index + 6])
    old = before[index] if index < len(before) else "<end>"
    new = after[index] if index < len(after) else "<end>"
    shape = lambda t: t if not (t[:1].isalnum() or t[:1] in "_\"'") else ("word" if not t[:1] in "\"'" else "literal")
    return f"{shape(old)}->{shape(new)}", f"token {index}: input `{window(before)}` output `{window(after)}`"


class TokenPreservationOracle:
    name = "token-preservation"
    needs_successful_run = True

    def check(self, context: Context, result: RunResult) -> list[Finding]:
        model = EditModel.from_config(context.config)
        if model.unsupported:
            return [abstain(self.name, model.unsupported)]
        if context.config.get("DisableFormat"):
            if result.output != context.case.text:
                return [Finding(self.name, "disable-format-changed-output", "")]
            return []
        before = canonicalize(context.case.text, model)
        after = canonicalize(result.output, model)
        findings = []
        if before.code != after.code:
            shape, detail = _first_mismatch(before.code, after.code)
            findings.append(Finding(self.name, "code-tokens:" + shape, detail))
        if set(before.includes) != set(after.includes) or len(after.includes) > len(before.includes):
            missing = sorted(set(before.includes) - set(after.includes))
            added = sorted((Counter(after.includes) - Counter(before.includes)).elements())
            findings.append(Finding(self.name, "include-directives", f"missing {missing} added {added}"))
        reordered = before.includes != after.includes
        old_comments, new_comments = "".join(before.comments), "".join(after.comments)
        if reordered:
            old_comments, new_comments = "".join(sorted(old_comments)), "".join(sorted(new_comments))
        if old_comments != new_comments:
            index = next((i for i, (a, b) in enumerate(zip(old_comments, new_comments)) if a != b), min(len(old_comments), len(new_comments)))
            detail = f"input `{old_comments[max(0, index - 30) : index + 30]}` output `{new_comments[max(0, index - 30) : index + 30]}`"
            findings.append(Finding(self.name, "comment-text", detail))
        return findings
