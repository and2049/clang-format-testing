from __future__ import annotations

from ..model import Finding, RunResult
from . import Context
from .crash import failure_signature


def first_difference(left: str, right: str) -> str:
    left_lines, right_lines = left.splitlines(), right.splitlines()
    for index, (a, b) in enumerate(zip(left_lines, right_lines)):
        if a != b:
            return f"line {index + 1}:\n- {a}\n+ {b}"
    shorter = min(len(left_lines), len(right_lines))
    extra = (left_lines + right_lines)[shorter : shorter + 1]
    return f"line {shorter + 1}: length differs ({len(left_lines)} vs {len(right_lines)} lines): {extra}"


class IdempotenceOracle:
    name = "idempotence"
    needs_successful_run = True

    def check(self, context: Context, result: RunResult) -> list[Finding]:
        second = context.formatter.format(result.output, context.style, context.case.filename)
        if not second.ok:
            return [Finding(self.name, "second-pass-failure:" + failure_signature(second), second.stderr[:2000])]
        if second.output == result.output:
            return []
        return [Finding(self.name, "second-pass-changes-output", first_difference(result.output, second.output))]
