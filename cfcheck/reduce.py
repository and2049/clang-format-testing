"""Shrinks a saved case while one chosen finding keeps its outcome."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import yaml

from .check import classify, evaluate
from .model import Case, Outcome, Severity, Style
from .oracles import all_oracles
from .runner import Formatter

T = TypeVar("T")


class BudgetExhausted(Exception):
    pass


def ddmin(items: Sequence[T], still_fails: Callable[[list[T]], bool]) -> list[T]:
    """Returns a subsequence on which still_fails holds and from which no
    single contiguous chunk at the finest granularity can be removed."""
    current = list(items)
    chunks = 2
    while len(current) >= 2:
        size = max(1, len(current) // chunks)
        removed = False
        start = 0
        while start < len(current):
            candidate = current[:start] + current[start + size :]
            if candidate and still_fails(candidate):
                current = candidate
                removed = True
            else:
                start += size
        if removed:
            chunks = max(chunks - 1, 2)
        elif size == 1:
            break
        else:
            chunks = min(chunks * 2, len(current))
    return current


@dataclass(frozen=True)
class Target:
    outcome: Outcome
    oracle: str
    signature: str


@dataclass
class Reduction:
    text: str
    options: dict
    tests: int
    target: Target


_SPLIT_POINTS = re.compile(r"(?<=[;{}])[ \t]*(?=\S)")


class Reducer:
    def __init__(self, base: Formatter, pr: Formatter | None, target: Target, filename: str, max_tests: int):
        self.base = base
        self.pr = pr
        self.target = target
        self.filename = filename
        self.max_tests = max_tests
        self.tests = 0
        self.oracles = all_oracles()

    def reproduces(self, text: str, options: dict) -> bool:
        if self.tests >= self.max_tests:
            raise BudgetExhausted
        self.tests += 1
        case = Case("reduce", self.filename, text)
        style = Style.from_dict("reduce", options)
        _, base_findings = evaluate(self.base, self.oracles, case, style)
        if self.pr is None:
            outcomes = [(Outcome.EXISTING, f) for f in base_findings if f.severity is Severity.VIOLATION]
        else:
            _, pr_findings = evaluate(self.pr, self.oracles, case, style)
            outcomes = classify(base_findings, pr_findings)
        return any(
            outcome is self.target.outcome and finding.oracle == self.target.oracle and finding.signature == self.target.signature
            for outcome, finding in outcomes
        )

    def reduce(self, text: str, options: dict) -> Reduction:
        if not self.reproduces(text, options):
            raise ValueError("the saved case does not reproduce the target finding with these binaries")
        try:
            text = self._reduce_lines(text, options)
            options = self._reduce_options(text, options)
            split = "\n".join(_SPLIT_POINTS.sub("\n", line) for line in text.split("\n"))
            if split != text and self.reproduces(split, options):
                text = self._reduce_lines(split, options)
            options = self._reduce_options(text, options)
        except BudgetExhausted:
            pass
        return Reduction(text, options, self.tests, self.target)

    def _reduce_lines(self, text: str, options: dict) -> str:
        lines = text.split("\n")
        kept = ddmin(lines, lambda candidate: self.reproduces("\n".join(candidate), options))
        return "\n".join(kept)

    def _reduce_options(self, text: str, options: dict) -> dict:
        current = dict(options)
        for key in list(current):
            if key == "BasedOnStyle":
                continue
            value = current[key]
            trial = {k: v for k, v in current.items() if k != key}
            if self.reproduces(text, trial):
                current = trial
            elif isinstance(value, list) and len(value) > 1:
                current[key] = ddmin(value, lambda candidate, key=key: self.reproduces(text, {**current, key: candidate}))
        if "BasedOnStyle" in current and current["BasedOnStyle"] != "LLVM":
            trial = {**current, "BasedOnStyle": "LLVM"}
            if self.reproduces(text, trial):
                current = trial
        return current


def pick_target(findings: dict, oracle: str | None, signature: str | None) -> Target:
    priority = [Outcome.REGRESSION, Outcome.FIX, Outcome.UNCLASSIFIED_CHANGE, Outcome.EXISTING]
    candidates = [
        Target(Outcome(entry["outcome"]), entry["oracle"], entry["signature"])
        for entry in findings["outcomes"]
        if (oracle is None or entry["oracle"] == oracle) and (signature is None or entry["signature"] == signature)
    ]
    candidates = [c for c in candidates if c.outcome is not Outcome.UNCLASSIFIED_CHANGE]
    if not candidates:
        raise ValueError("no oracle finding in this case matches the requested oracle and signature")
    return min(candidates, key=lambda c: priority.index(c.outcome))


def reduce_case_dir(
    case_dir: str, base_binary: str, pr_binary: str | None, cache_dir: str | None, oracle: str | None, signature: str | None, max_tests: int
) -> Reduction:
    directory = Path(case_dir)
    findings = json.loads((directory / "findings.json").read_text())
    target = pick_target(findings, oracle, signature)
    text = (directory / "input.cpp").read_text()
    options = yaml.safe_load((directory / "style.yaml").read_text()) or {}
    filename = "reduced" + (Path(findings.get("filename", "")).suffix or ".cpp")
    reducer = Reducer(Formatter(base_binary, cache_dir), Formatter(pr_binary, cache_dir) if pr_binary else None, target, filename, max_tests)
    reduction = reducer.reduce(text, options)
    (directory / "reduced.cpp").write_text(reduction.text)
    (directory / "reduced-style.yaml").write_text(yaml.safe_dump(reduction.options, sort_keys=False, width=10000))
    return reduction
