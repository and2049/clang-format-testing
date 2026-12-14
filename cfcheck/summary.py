"""An optional agent-written reading of a finished report.

The oracle report decides outcomes. The summary is commentary placed above
it: code writes a form listing what the oracles found, an agent fills the
form in, and code checks the result before it is shown."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .report import fit_issue_body

TBD = "TBD"
REGRESSION_ASSESSMENTS = ("Likely real regression", "Likely intended change", "Likely oracle false positive", "Uncertain")
UNCLASSIFIED_ASSESSMENTS = ("Consistent with the change", "Partly unexpected", "Unexpected", "Uncertain")
SUMMARY_LIMIT = 12_000
_NONE_REPORTED = "None reported by the oracles."
_HEADINGS = ("## Overview", "## Regressions", "## Unclassified output changes", "## Suggested checks for a reviewer")


class SummaryState(Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    ABSENT = "absent"


@dataclass(frozen=True)
class Checked:
    state: SummaryState
    text: str
    reason: str | None = None


def _outcomes(out_dir: Path) -> tuple[dict[tuple[str, str], int], int]:
    regressions: dict[tuple[str, str], int] = {}
    unclassified = 0
    for findings in sorted(out_dir.glob("*/findings.jsonl")):
        for line in findings.read_text().splitlines():
            record = json.loads(line)
            if record["outcome"] == "regression":
                key = (record["oracle"], record["signature"])
                regressions[key] = regressions.get(key, 0) + 1
            elif record["outcome"] == "unclassified-change":
                unclassified += 1
    return regressions, unclassified


def template(out_dir: str) -> str:
    regressions, unclassified = _outcomes(Path(out_dir))
    lines = ["## Overview", "", TBD, "", "## Regressions", ""]
    if not regressions:
        lines += [_NONE_REPORTED, ""]
    for (oracle, signature), pairs in sorted(regressions.items()):
        lines += [
            f"### `{oracle}`: `{signature}` ({pairs} pairs)",
            "",
            f"- **Assessment:** {TBD}",
            f"- **Evidence:** {TBD}",
            f"- **Related change:** {TBD}",
            "",
        ]
    lines += ["## Unclassified output changes", ""]
    if unclassified:
        lines += [f"{unclassified} pairs differ without an oracle objecting.", "", f"- **Assessment:** {TBD}", f"- **Description:** {TBD}", ""]
    else:
        lines += [_NONE_REPORTED, ""]
    lines += ["## Suggested checks for a reviewer", "", TBD, ""]
    return "\n".join(lines)


def neutralize(text: str) -> str:
    """Rewrites anything GitHub would turn into a notification or a
    cross-reference on another repository: mentions, issue and pull request
    references, and links."""
    text = re.sub(r"https?://\S+", "(link removed)", text)
    text = re.sub(r"\b[\w.-]+/[\w.-]+#(\d+)", r"number \1", text)
    text = re.sub(r"(?<![\w&])#(\d+)", r"number \1", text)
    text = re.sub(r"\bGH-(\d+)", r"number \1", text, flags=re.I)
    text = re.sub(r"(?<![\w`])@([A-Za-z0-9][\w-]*)", r"\1", text)
    return text


def _sections(text: str) -> dict[str, str] | None:
    positions = [text.find(heading) for heading in _HEADINGS]
    if any(position < 0 for position in positions) or positions != sorted(positions):
        return None
    bounds = positions + [len(text)]
    return {heading: text[bounds[i] : bounds[i + 1]] for i, heading in enumerate(_HEADINGS)}


def _field_values(section: str, name: str) -> list[str]:
    return [value.strip() for value in re.findall(rf"^- \*\*{re.escape(name)}:\*\*[ \t]*(.*)$", section, re.M)]


def check(text: str | None, expected: str) -> Checked:
    """Accepts a filled-in form only if it still has the shape of `expected`,
    the form that was handed out."""
    if text is None or not text.strip() or text.strip() == expected.strip():
        return Checked(SummaryState.ABSENT, "", "the agent produced no summary")
    sections = _sections(text)
    if sections is None:
        return Checked(SummaryState.REJECTED, "", "the form's sections were removed or reordered")
    if re.search(rf"(^|[\s*]){TBD}\s*$", text, re.M):
        return Checked(SummaryState.REJECTED, "", "some fields were left unfilled")
    if re.findall(r"^### .*$", text, re.M) != re.findall(r"^### .*$", expected, re.M):
        return Checked(SummaryState.REJECTED, "", "the list of regressions was altered")
    for heading, allowed in (("## Regressions", REGRESSION_ASSESSMENTS), ("## Unclassified output changes", UNCLASSIFIED_ASSESSMENTS)):
        wanted = len(_field_values(_sections(expected)[heading], "Assessment"))
        values = _field_values(sections[heading], "Assessment")
        if len(values) != wanted or any(value not in allowed for value in values):
            return Checked(SummaryState.REJECTED, "", f"an assessment under '{heading[3:]}' is not one of the allowed values")
    if len(text) > SUMMARY_LIMIT:
        return Checked(SummaryState.REJECTED, "", f"the summary is longer than {SUMMARY_LIMIT} characters")
    return Checked(SummaryState.ACCEPTED, neutralize(text).strip() + "\n")


def issue_body(checked: Checked, report_markdown: str, model: str) -> str:
    if checked.state is SummaryState.ACCEPTED:
        banner = (
            f"> Written by an AI agent (`{model}`) that read this report, the change and the clang-format sources. "
            "It ran nothing and may be wrong; the oracle report below is the result."
        )
        block = f"# Agent summary\n\n{banner}\n\n{checked.text}"
    else:
        block = f"# Agent summary\n\nNot available: {checked.reason}.\n"
    return fit_issue_body(f"{block}\n---\n\n{report_markdown}")


def finish(form_path: str, expected_path: str, out_dir: str, model: str) -> Checked:
    form = Path(form_path)
    checked = check(form.read_text() if form.exists() else None, Path(expected_path).read_text())
    out = Path(out_dir)
    (out / "issue.md").write_text(issue_body(checked, (out / "report.md").read_text(), model))
    return checked
