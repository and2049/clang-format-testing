import json

from cfcheck import summary
from cfcheck.summary import SummaryState


def write_findings(tmp_path, records):
    for corpus, rows in records.items():
        directory = tmp_path / corpus
        directory.mkdir()
        (directory / "findings.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))


def finding(outcome, oracle="o", signature="s"):
    return {"case": "c", "style": "x", "outcome": outcome, "oracle": oracle, "signature": signature, "count": 1, "artifacts": None}


def form(tmp_path):
    write_findings(
        tmp_path,
        {
            "generated": [finding("regression"), finding("regression"), finding("existing", signature="old")],
            "projects": [finding("regression", signature="t"), finding("unclassified-change", "differential", "output-differs")],
        },
    )
    return summary.template(str(tmp_path))


def fill(text, regression="Likely real regression", unclassified="Uncertain"):
    head, tail = text.split("## Unclassified output changes")
    head = head.replace("**Assessment:** TBD", f"**Assessment:** {regression}")
    tail = tail.replace("**Assessment:** TBD", f"**Assessment:** {unclassified}")
    return (head + "## Unclassified output changes" + tail).replace("TBD", "Some text.")


def test_template_lists_regressions_across_corpora_and_ignores_existing(tmp_path):
    text = form(tmp_path)
    assert "### `o`: `s` (2 pairs)" in text and "### `o`: `t` (1 pairs)" in text
    assert "old" not in text
    assert "1 pairs differ without an oracle objecting." in text


def test_template_without_findings_has_only_free_text_fields(tmp_path):
    write_findings(tmp_path, {"generated": [finding("existing")]})
    text = summary.template(str(tmp_path))
    assert text.count("None reported by the oracles.") == 2
    assert text.count("TBD") == 2
    assert summary.check(text.replace("TBD", "Fine."), text).state is SummaryState.ACCEPTED


def test_filled_form_is_accepted(tmp_path):
    expected = form(tmp_path)
    assert summary.check(fill(expected), expected).state is SummaryState.ACCEPTED


def test_untouched_or_missing_form_is_absent(tmp_path):
    expected = form(tmp_path)
    assert summary.check(expected, expected).state is SummaryState.ABSENT
    assert summary.check(None, expected).state is SummaryState.ABSENT
    assert summary.check("  \n", expected).state is SummaryState.ABSENT


def test_form_is_rejected_when_its_shape_or_values_are_wrong(tmp_path):
    expected = form(tmp_path)
    good = fill(expected)
    rejected = {
        "unfilled": good.replace("Some text.", "TBD", 1),
        "bad value": fill(expected, regression="Definitely fine"),
        "bad unclassified value": fill(expected, unclassified="Likely real regression"),
        "dropped regression": good.replace("### `o`: `t` (1 pairs)", ""),
        "renamed regression": good.replace("### `o`: `t`", "### `o`: `harmless`"),
        "extra regression": good.replace("## Unclassified", "### `o`: `u` (9 pairs)\n\n## Unclassified"),
        "missing section": good.replace("## Suggested checks for a reviewer", "## Other"),
        "too long": good + "x" * summary.SUMMARY_LIMIT,
    }
    for name, text in rejected.items():
        assert summary.check(text, expected).state is SummaryState.REJECTED, name


def test_neutralize_removes_everything_github_would_link_or_notify():
    text = summary.neutralize(
        "See llvm/llvm-project#249685, #12 and GH-7 at https://github.com/llvm/llvm-project/pull/1 by @someone; `@interface` and a#1 stay."
    )
    assert text == "See number 249685, number 12 and number 7 at (link removed) by someone; `@interface` and a#1 stay."


def test_finish_puts_an_accepted_summary_above_the_report_and_explains_a_rejected_one(tmp_path):
    expected = form(tmp_path)
    (tmp_path / "expected.md").write_text(expected)
    (tmp_path / "report.md").write_text("# clang-format check report\n\nbody\n")
    (tmp_path / "summary.md").write_text(fill(expected) + "\nmention @someone\n")
    checked = summary.finish(str(tmp_path / "summary.md"), str(tmp_path / "expected.md"), str(tmp_path), "model-x")
    body = (tmp_path / "issue.md").read_text()
    assert checked.state is SummaryState.ACCEPTED
    assert body.index("# Agent summary") < body.index("AI agent (`model-x`)") < body.index("# clang-format check report")
    assert "@someone" not in body

    (tmp_path / "summary.md").write_text(expected.replace("TBD", "x", 1))
    checked = summary.finish(str(tmp_path / "summary.md"), str(tmp_path / "expected.md"), str(tmp_path), "model-x")
    body = (tmp_path / "issue.md").read_text()
    assert checked.state is SummaryState.REJECTED
    assert "Not available: some fields were left unfilled." in body and "# clang-format check report" in body
