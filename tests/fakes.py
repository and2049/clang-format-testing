from cfcheck.model import Case, RunResult, RunStatus, Style
from cfcheck.oracles import Context

BASE_CONFIG = {
    "Language": "Cpp",
    "FixNamespaceComments": True,
    "ShortNamespaceLines": 1,
    "SortIncludes": {"Enabled": True},
    "SortUsingDeclarations": "LexicographicNumeric",
    "QualifierAlignment": "Leave",
    "RemoveParentheses": "Leave",
    "EnumTrailingComma": "Leave",
    "InsertTrailingCommas": "None",
}


class FakeFormatter:
    def __init__(self, second_pass=None):
        self.second_pass = second_pass

    def format(self, text, style, filename, extra_args=()):
        if self.second_pass is None:
            return ok(text)
        return self.second_pass


def ok(output):
    return RunResult(RunStatus.OK, 0, output, "")


def context(text, **config):
    merged = dict(BASE_CONFIG)
    merged.update(config)
    return Context(FakeFormatter(), Case("case", "x.cpp", text), Style.from_dict("style", {}), merged)


def signatures(findings):
    return sorted((f.signature, f.count) for f in findings if f.severity.value == "violation")


def abstentions(findings):
    return sorted(f.signature for f in findings if f.severity.value == "abstain")
