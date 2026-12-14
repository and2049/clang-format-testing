from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from multiprocessing import Pool
from pathlib import Path

from .model import Case, CaseReport, Finding, Outcome, RunResult, Severity, Style
from .oracles import Context, Oracle, all_oracles
from .oracles.idempotence import first_difference
from .runner import Formatter


@dataclass(frozen=True)
class Settings:
    base_binary: str
    pr_binary: str | None
    cache_dir: str | None
    out_dir: str
    save_existing: bool


_state: dict = {}


def _initialize(settings: Settings) -> None:
    _state["settings"] = settings
    _state["base"] = Formatter(settings.base_binary, settings.cache_dir)
    _state["pr"] = Formatter(settings.pr_binary, settings.cache_dir) if settings.pr_binary else None
    _state["oracles"] = all_oracles()


def evaluate(formatter: Formatter, oracles: list[Oracle], case: Case, style: Style) -> tuple[RunResult, list[Finding]]:
    result = formatter.format(case.text, style, case.filename)
    context = Context(formatter, case, style, formatter.effective_config(style, case.filename))
    findings: list[Finding] = []
    for oracle in oracles:
        if oracle.needs_successful_run and not result.ok:
            continue
        findings.extend(oracle.check(context, result))
    return result, findings


def classify(base: list[Finding], pr: list[Finding]) -> list[tuple[Outcome, Finding]]:
    base_by_key = {(f.oracle, f.signature): f for f in base if f.severity is Severity.VIOLATION}
    pr_by_key = {(f.oracle, f.signature): f for f in pr if f.severity is Severity.VIOLATION}
    outcomes: list[tuple[Outcome, Finding]] = []
    for key in sorted(base_by_key.keys() | pr_by_key.keys()):
        before, after = base_by_key.get(key), pr_by_key.get(key)
        before_count = before.count if before else 0
        after_count = after.count if after else 0
        if after_count > before_count:
            assert after is not None
            outcomes.append((Outcome.REGRESSION, after))
        elif after_count < before_count:
            assert before is not None
            outcomes.append((Outcome.FIX, before))
        if before and after and min(before_count, after_count) > 0 and before_count == after_count:
            outcomes.append((Outcome.EXISTING, after))
    return outcomes


def _check_pair(pair: tuple[Case, Style]) -> CaseReport:
    case, base_style = pair
    style = base_style.with_overlay(case.style_overlay)
    settings: Settings = _state["settings"]
    base_result, base_findings = evaluate(_state["base"], _state["oracles"], case, style)
    report = CaseReport(case.case_id, style.style_id, False)
    report.abstentions = sorted({f"{f.oracle}:{f.signature}" for f in base_findings if f.severity is Severity.ABSTAIN})
    pr_result = None
    if _state["pr"] is None:
        report.outcomes = [(Outcome.EXISTING, f) for f in base_findings if f.severity is Severity.VIOLATION]
    else:
        pr_result, pr_findings = evaluate(_state["pr"], _state["oracles"], case, style)
        report.outputs_differ = (base_result.status, base_result.output) != (pr_result.status, pr_result.output)
        report.outcomes = classify(base_findings, pr_findings)
        decided = any(outcome in (Outcome.REGRESSION, Outcome.FIX) for outcome, _ in report.outcomes)
        if report.outputs_differ and not decided:
            change = Finding("differential", "output-differs", first_difference(base_result.output, pr_result.output))
            report.outcomes.append((Outcome.UNCLASSIFIED_CHANGE, change))
    interesting = any(outcome is not Outcome.EXISTING for outcome, _ in report.outcomes)
    if interesting or (settings.save_existing and report.outcomes):
        report.artifact_dir = _save(settings.out_dir, case, style, base_result, pr_result, report)
    return report


def _save(out_dir: str, case: Case, style: Style, base: RunResult, pr: RunResult | None, report: CaseReport) -> str:
    key = hashlib.sha256(f"{case.case_id}\0{style.to_yaml()}".encode()).hexdigest()[:12]
    directory = Path(out_dir) / "cases" / key
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "input.cpp").write_text(case.text)
    (directory / "style.yaml").write_text(style.to_yaml())
    (directory / "base.out").write_text(base.output)
    (directory / "base.err").write_text(base.stderr)
    if pr is not None:
        (directory / "pr.out").write_text(pr.output)
        (directory / "pr.err").write_text(pr.stderr)
    summary = {
        "case": case.case_id,
        "style": style.style_id,
        "filename": case.filename,
        "outcomes": [
            {"outcome": o.value, "oracle": f.oracle, "signature": f.signature, "count": f.count, "detail": f.detail} for o, f in report.outcomes
        ],
    }
    (directory / "findings.json").write_text(json.dumps(summary, indent=1))
    return f"cases/{key}"


def pair_up(cases: Iterable[Case], styles: list[Style], pairing: str) -> Iterator[tuple[Case, Style]]:
    for index, case in enumerate(cases):
        if pairing == "cycle":
            yield case, styles[index % len(styles)]
        else:
            for style in styles:
                yield case, style


@dataclass
class RunSummary:
    pairs: int
    reports: list[CaseReport]
    abstentions: Counter


def run(settings: Settings, cases: Iterable[Case], styles: list[Style], pairing: str, jobs: int) -> RunSummary:
    reports: list[CaseReport] = []
    abstentions: Counter = Counter()
    pairs = 0
    with Pool(jobs, initializer=_initialize, initargs=(settings,)) as pool:
        for report in pool.imap_unordered(_check_pair, pair_up(cases, styles, pairing), chunksize=4):
            pairs += 1
            abstentions.update(report.abstentions)
            if report.outcomes:
                reports.append(report)
    reports.sort(key=lambda r: (r.case_id, r.style_id))
    return RunSummary(pairs, reports, abstentions)
