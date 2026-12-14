from cfcheck import generator
from cfcheck.check import classify, pair_up
from cfcheck.model import Finding, Outcome, RunResult, RunStatus, Severity, Style
from cfcheck.oracles.crash import CrashOracle, failure_signature
from cfcheck.oracles.format_off import FormatOffOracle
from cfcheck.oracles.idempotence import IdempotenceOracle
from cfcheck.oracles import Context

from fakes import FakeFormatter, abstentions, context, ok, signatures


def finding(signature, count=1, oracle="o", severity=Severity.VIOLATION):
    return Finding(oracle, signature, "", severity, count)


def outcomes(base, pr):
    return sorted((o.value, f.signature) for o, f in classify(base, pr))


def test_classify_new_fixed_and_shared_findings():
    assert outcomes([finding("a")], [finding("a"), finding("b")]) == [("existing", "a"), ("regression", "b")]
    assert outcomes([finding("a"), finding("b")], [finding("a")]) == [("existing", "a"), ("fix", "b")]
    assert outcomes([], []) == []


def test_classify_uses_counts_within_one_signature():
    assert outcomes([finding("a", 1)], [finding("a", 3)]) == [("regression", "a")]
    assert outcomes([finding("a", 3)], [finding("a", 1)]) == [("fix", "a")]


def test_classify_ignores_abstentions_and_separates_oracles():
    assert outcomes([finding("a", severity=Severity.ABSTAIN)], [finding("a", severity=Severity.ABSTAIN)]) == []
    assert outcomes([finding("a", oracle="x")], [finding("a", oracle="y")]) == [("fix", "a"), ("regression", "a")]


def test_pairing_modes():
    styles = [Style.from_dict("s1", {}), Style.from_dict("s2", {})]
    cases = [generator.generate(seed) for seed in range(3)]
    assert len(list(pair_up(cases, styles, "product"))) == 6
    assert [s.style_id for _, s in pair_up(cases, styles, "cycle")] == ["s1", "s2", "s1"]


def test_generator_is_deterministic_and_carries_its_macros():
    first, second = generator.generate(11), generator.generate(11)
    assert first == second
    assert generator.generate(12).text != first.text
    style = Style.from_dict("s", {"BasedOnStyle": "LLVM"}).with_overlay(first.style_overlay)
    assert ("Macros:" in style.to_yaml()) == bool(first.style_overlay)


def test_failure_signatures_are_stable_across_line_numbers_and_paths():
    stderr = "Assertion failed: (Tok), function parse, file /a/b/X.cpp, line 12.\nStack dump:"
    crash = RunResult(RunStatus.CRASH, -6, "", stderr)
    moved = RunResult(RunStatus.CRASH, -6, "", stderr.replace("line 12", "line 99").replace("/a/b", "/c"))
    assert failure_signature(crash) == failure_signature(moved) == "assert:X.cpp:Tok"
    assert failure_signature(RunResult(RunStatus.CRASH, -11, "", "")) == "signal:11"
    assert failure_signature(RunResult(RunStatus.TIMEOUT, -1, "", "timeout")) == "timeout"
    overlap = RunResult(RunStatus.ERROR_EXIT, 0, "", "The new replacement overlaps at 120\n")
    assert failure_signature(overlap) == "exit:0:The new replacement overlaps at N"


def test_crash_oracle_reports_only_failures():
    assert CrashOracle().check(context("x"), ok("x")) == []
    assert signatures(CrashOracle().check(context("x"), RunResult(RunStatus.CRASH, -6, "", ""))) == [("signal:6", 1)]


def test_idempotence_oracle():
    base = context("int  x;")
    assert IdempotenceOracle().check(base, ok("int x;")) == []
    unstable = Context(FakeFormatter(ok("int x ;")), base.case, base.style, base.config)
    assert signatures(IdempotenceOracle().check(unstable, ok("int x;"))) == [("second-pass-changes-output", 1)]
    crashing = Context(FakeFormatter(RunResult(RunStatus.CRASH, -6, "", "")), base.case, base.style, base.config)
    assert signatures(IdempotenceOracle().check(crashing, ok("int x;"))) == [("second-pass-failure:signal:6", 1)]


def test_format_off_regions_must_survive():
    source = "int  a;\n// clang-format off\nint  b;\n// clang-format on\nint  c;\n/* clang-format off */\nint  d;\n"
    good = "int a;\n// clang-format off\nint  b;\n// clang-format on\nint c;\n/* clang-format off */\nint  d;\n"
    bad = good.replace("int  d;", "int d;")
    oracle = FormatOffOracle()
    assert oracle.check(context(source), ok(good)) == []
    assert signatures(oracle.check(context(source), ok(bad))) == [("disabled-region-modified", 1)]
    assert oracle.check(context("int a;"), ok("int a;")) == []
    assert abstentions(oracle.check(context(source), ok("int a;"))) == ["marker-count-changed"]


def test_change_reference_contains_nothing_github_would_link():
    import re

    from cfcheck.report import change_reference

    for text in (change_reference(12345, None), change_reference(None, "selftest/x.patch"), change_reference(None, None)):
        assert text.startswith("`") and text.endswith("`") or text == "`main` only"
        assert not re.search(r"#\d|https?://|[\w.-]+/[\w.-]+#", text)
        assert "/" not in text.replace("`main` only", "")


def test_issue_body_is_cut_at_a_section_and_stays_well_formed():
    from cfcheck.report import fit_issue_body

    short = "# r\n\n### a\ntext\n"
    assert fit_issue_body(short) == short
    section = "\n### group\n<details><summary>x</summary>\n\n```cpp\n" + "int x;\n" * 200 + "```\n\n</details>\n"
    body = fit_issue_body("# report\n" + section * 30, limit=5000)
    assert len(body) <= 5000
    assert "Truncated" in body
    assert body.count("```") % 2 == 0
    assert body.count("<details>") == body.count("</details>")


def test_evenly_spaced_sampling_is_deterministic_and_bounded():
    from cfcheck.corpus import evenly_spaced

    names = [f"f{i:03}" for i in range(100)]
    assert evenly_spaced(names, None) == names
    assert evenly_spaced(names, 200) == names
    picked = evenly_spaced(names, 10)
    assert picked == [f"f{i:03}" for i in range(0, 100, 10)]
    assert evenly_spaced(names[:3], 2) == ["f000", "f001"]
