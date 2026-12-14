from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .check import RunSummary, Settings
from .ledger import Ledger
from .model import CaseReport, Finding, Outcome
from .runner import binary_digest

_TITLES = {
    Outcome.REGRESSION: "Regressions: the PR violates an oracle the baseline satisfies",
    Outcome.FIX: "Fixes: the baseline violates an oracle the PR satisfies",
    Outcome.UNCLASSIFIED_CHANGE: "Unclassified changes: outputs differ and no oracle decides",
    Outcome.EXISTING: "Existing violations: present in both binaries",
}
_EXAMPLES = 3
_INLINE_LINES = 40
ISSUE_BODY_LIMIT = 60_000
_TRUNCATION_NOTE = "\n\n_Truncated to fit an issue body. The full report is in the run's artifact._\n"


def change_reference(pr_number: int | None, patch: str | None) -> str:
    """Names the change under test without text GitHub would turn into a link
    or a cross-reference on the pull request."""
    if pr_number is not None:
        return f"`llvm-project pull request {pr_number}`"
    if patch is not None:
        return f"`patch {Path(patch).name}`"
    return "`main` only"


def fit_issue_body(markdown: str, limit: int = ISSUE_BODY_LIMIT) -> str:
    if len(markdown) <= limit:
        return markdown
    budget = limit - len(_TRUNCATION_NOTE)
    cut = markdown.rfind("\n### ", 0, budget)
    if cut <= 0:
        cut = markdown.rfind("\n", 0, budget)
    body = markdown[: max(cut, 0)]
    if body.count("<details>") > body.count("</details>"):
        body += "\n\n</details>"
    if body.count("```") % 2:
        body += "\n```"
    return body + _TRUNCATION_NOTE


def _groups(summary: RunSummary, outcome: Outcome) -> dict[tuple[str, str], list[tuple[CaseReport, Finding]]]:
    grouped: dict[tuple[str, str], list[tuple[CaseReport, Finding]]] = defaultdict(list)
    for report in summary.reports:
        for found, finding in report.outcomes:
            if found is outcome:
                grouped[(finding.oracle, finding.signature)].append((report, finding))
    return grouped


def _smallest(out_dir: Path, entries: list[tuple[CaseReport, Finding]]) -> list[tuple[CaseReport, Finding]]:
    def size(entry: tuple[CaseReport, Finding]) -> int:
        directory = entry[0].artifact_dir
        path = out_dir / directory / "input.cpp" if directory else None
        return path.stat().st_size if path and path.exists() else 1 << 30

    return sorted(entries, key=size)[:_EXAMPLES]


def _inline_example(out_dir: Path, report: CaseReport) -> list[str]:
    if not report.artifact_dir:
        return []
    directory = out_dir / report.artifact_dir
    text = (directory / "input.cpp").read_text()
    if text.count("\n") > _INLINE_LINES:
        return []
    lines = ["", "<details><summary>Smallest example</summary>", "", "```yaml", (directory / "style.yaml").read_text().rstrip(), "```"]
    for label, name in (("input", "input.cpp"), ("baseline", "base.out"), ("PR", "pr.out")):
        path = directory / name
        if path.exists():
            lines += [f"{label}:", "```cpp", path.read_text().rstrip(), "```"]
    return lines + ["", "</details>", ""]


def _ledger_note(ledger: Ledger | None, outcome: Outcome, oracle: str, signature: str) -> str:
    if ledger is None or outcome not in (Outcome.EXISTING, Outcome.FIX):
        return ""
    entry = ledger.known(oracle, signature)
    if entry is None:
        return ", not in the ledger"
    return f", known since {entry.first_seen[:12]}" + (f", {entry.issue}" if entry.issue else "")


def render(
    settings: Settings, summary: RunSummary, sources: list[str], style_count: int, ledger: Ledger | None = None, subject: str | None = None
) -> str:
    out_dir = Path(settings.out_dir)
    lines = ["# clang-format check report", ""]
    if subject:
        lines.append(f"- Change under test: {subject}")
    lines.append(f"- Baseline binary: `{binary_digest(settings.base_binary)}`")
    if settings.pr_binary:
        lines.append(f"- PR binary: `{binary_digest(settings.pr_binary)}`")
    lines.append(f"- Corpus: {', '.join(f'`{s}`' for s in sources)}")
    lines.append(f"- Styles: {style_count}; case and style pairs checked: {summary.pairs}")
    differing = sum(1 for r in summary.reports if r.outputs_differ)
    if settings.pr_binary:
        lines.append(f"- Pairs where the two outputs differ: {differing}")
    lines.append("")
    order = [Outcome.REGRESSION, Outcome.FIX, Outcome.UNCLASSIFIED_CHANGE, Outcome.EXISTING]
    lines += ["| Outcome | Pairs | Distinct signatures |", "| --- | --- | --- |"]
    for outcome in order:
        grouped = _groups(summary, outcome)
        pairs = len({(r.case_id, r.style_id) for entries in grouped.values() for r, _ in entries})
        lines.append(f"| {outcome.value} | {pairs} | {len(grouped)} |")
    lines.append("")
    for outcome in order:
        grouped = _groups(summary, outcome)
        if not grouped:
            continue
        lines += [f"## {_TITLES[outcome]}", ""]
        for (oracle, signature), entries in sorted(grouped.items(), key=lambda item: -len(item[1])):
            lines.append(f"### `{oracle}`: `{signature}` ({len(entries)} pairs){_ledger_note(ledger, outcome, oracle, signature)}")
            lines.append("")
            examples = _smallest(out_dir, entries)
            for report, finding in examples:
                where = f" (`{report.artifact_dir}`)" if report.artifact_dir else ""
                lines.append(f"- `{report.case_id}` with `{report.style_id}`{where}")
                for detail_line in finding.detail.splitlines()[:3]:
                    lines.append(f"  - `{detail_line[:300]}`")
            if outcome is not Outcome.EXISTING and examples:
                lines += _inline_example(out_dir, examples[0][0])
            lines.append("")
    if summary.abstentions:
        lines += ["## Abstentions", "", "| Oracle and reason | Pairs |", "| --- | --- |"]
        for reason, count in summary.abstentions.most_common():
            lines.append(f"| `{reason}` | {count} |")
        lines.append("")
    return "\n".join(lines)


def write(
    settings: Settings, summary: RunSummary, sources: list[str], style_count: int, ledger: Ledger | None = None, subject: str | None = None
) -> str:
    out = Path(settings.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    markdown = render(settings, summary, sources, style_count, ledger, subject)
    (out / "report.md").write_text(markdown)
    (out / "issue.md").write_text(fit_issue_body(markdown))
    with (out / "findings.jsonl").open("w") as handle:
        for report in summary.reports:
            for outcome, finding in report.outcomes:
                record = {
                    "case": report.case_id,
                    "style": report.style_id,
                    "outcome": outcome.value,
                    "oracle": finding.oracle,
                    "signature": finding.signature,
                    "count": finding.count,
                    "artifacts": report.artifact_dir,
                }
                handle.write(json.dumps(record) + "\n")
    return str(out / "report.md")
