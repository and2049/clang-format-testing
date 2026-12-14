from __future__ import annotations

import re

from ..model import Finding, RunResult
from . import Context, abstain

_MARKER = re.compile(r"^[ \t]*(?://|/\*)\s*clang-format (off|on)\b[^\n]*$", re.M)


def disabled_regions(text: str) -> list[str] | None:
    regions = []
    start = None
    for marker in _MARKER.finditer(text):
        if marker.group(1) == "off" and start is None:
            start = marker.end()
        elif marker.group(1) == "on" and start is not None:
            regions.append(text[start : marker.start()])
            start = None
    if start is not None:
        regions.append(text[start:])
    return regions


class FormatOffOracle:
    name = "format-off-preserved"
    needs_successful_run = True

    def check(self, context: Context, result: RunResult) -> list[Finding]:
        before = disabled_regions(context.case.text)
        if not before:
            return []
        after = disabled_regions(result.output)
        if after is None or len(after) != len(before):
            return [abstain(self.name, "marker-count-changed")]
        normalize = lambda region: region.replace("\r\n", "\n").rstrip()
        for index, (a, b) in enumerate(zip(before, after)):
            if normalize(a) != normalize(b):
                return [Finding(self.name, "disabled-region-modified", f"region {index + 1}:\n--- input\n{a}\n--- output\n{b}")]
        return []
