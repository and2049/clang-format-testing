import json

import pytest

from cfcheck.ledger import EntryState, Ledger, observed_failures, update
from cfcheck.model import Outcome
from cfcheck.reduce import ddmin, pick_target


def test_ddmin_finds_the_two_needed_items():
    calls = []

    def fails(candidate):
        calls.append(len(candidate))
        return 3 in candidate and 17 in candidate

    assert ddmin(list(range(40)), fails) == [3, 17]
    assert len(calls) < 400


def test_ddmin_keeps_order_and_handles_single_and_adjacent_items():
    assert ddmin(list("abcdefgh"), lambda c: "".join(c).find("f") >= 0) == ["f"]
    assert ddmin(list("abcdefgh"), lambda c: "de" in "".join(c)) == ["d", "e"]
    assert ddmin(["only"], lambda c: True) == ["only"]


def test_ddmin_never_tests_the_empty_list_and_keeps_everything_when_all_needed():
    seen_empty = []

    def fails(candidate):
        seen_empty.append(not candidate)
        return len(candidate) == 5

    assert ddmin([1, 2, 3, 4, 5], fails) == [1, 2, 3, 4, 5]
    assert not any(seen_empty)


def outcomes(*entries):
    return {"outcomes": [{"outcome": o, "oracle": oracle, "signature": s} for o, oracle, s in entries]}


def test_pick_target_prefers_regressions_and_honours_filters():
    findings = outcomes(("existing", "a", "x"), ("fix", "a", "y"), ("regression", "b", "z"))
    assert pick_target(findings, None, None).signature == "z"
    assert pick_target(findings, "a", None).outcome is Outcome.FIX
    assert pick_target(findings, "a", "x").outcome is Outcome.EXISTING


def test_pick_target_rejects_cases_without_an_oracle_finding():
    with pytest.raises(ValueError):
        pick_target(outcomes(("unclassified-change", "differential", "output-differs")), None, None)
    with pytest.raises(ValueError):
        pick_target(outcomes(("regression", "a", "x")), "missing", None)


def write_findings(path, records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def record(outcome, signature, case="c1"):
    return {"case": case, "style": "s", "outcome": outcome, "oracle": "o", "signature": signature, "count": 1, "artifacts": None}


def test_ledger_tracks_new_present_and_vanished_failures(tmp_path):
    findings = tmp_path / "findings.jsonl"
    write_findings(findings, [record("existing", "a"), record("existing", "a", "c2"), record("fix", "b"), record("regression", "r")])
    observed = observed_failures(str(findings))
    assert set(observed) == {("o", "a"), ("o", "b")}
    assert observed[("o", "a")]["pairs"] == 2

    ledger_path = tmp_path / "known.yaml"
    ledger = Ledger.load(str(ledger_path))
    assert update(ledger, observed, "rev1") == {("o", "a"): EntryState.NEW, ("o", "b"): EntryState.NEW}
    ledger.entries[("o", "a")].issue = "tracked elsewhere"
    ledger.save(str(ledger_path))

    write_findings(findings, [record("existing", "a")])
    reloaded = Ledger.load(str(ledger_path))
    states = update(reloaded, observed_failures(str(findings)), "rev2")
    assert states == {("o", "a"): EntryState.STILL_PRESENT, ("o", "b"): EntryState.NOT_OBSERVED}
    entry = reloaded.known("o", "a")
    assert (entry.first_seen, entry.last_seen, entry.issue, entry.pairs) == ("rev1", "rev2", "tracked elsewhere", 1)
    assert reloaded.known("o", "b").last_seen == "rev1"
    assert reloaded.known("o", "missing") is None


def test_reducer_keeps_the_extension_of_the_original_file(tmp_path, monkeypatch):
    import json

    from cfcheck import reduce

    seen = []

    class Recorder:
        def __init__(self, base, pr, target, filename, max_tests):
            seen.append(filename)

        def reduce(self, text, options):
            return type("Result", (), {"text": text, "options": options})()

    monkeypatch.setattr(reduce, "Reducer", Recorder)
    monkeypatch.setattr(reduce, "Formatter", lambda binary, cache: None)
    outcome = {"outcome": "regression", "oracle": "o", "signature": "s"}
    for filename, expected in (("lib/a.m", "reduced.m"), (None, "reduced.cpp")):
        findings = {"outcomes": [outcome]} | ({"filename": filename} if filename else {})
        (tmp_path / "findings.json").write_text(json.dumps(findings))
        (tmp_path / "input.cpp").write_text("int x;\n")
        (tmp_path / "style.yaml").write_text("{}\n")
        reduce.reduce_case_dir(str(tmp_path), "base", None, None, None, None, 10)
    assert seen == ["reduced.m", "reduced.cpp"]
