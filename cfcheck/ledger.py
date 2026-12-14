"""A tracked record of oracle violations already present on main.

Entries are keyed by oracle and signature. Hand-written fields (`issue`,
`note`) survive updates."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import yaml


class EntryState(Enum):
    NEW = "new"
    STILL_PRESENT = "still-present"
    NOT_OBSERVED = "not-observed"


@dataclass
class Entry:
    oracle: str
    signature: str
    first_seen: str
    last_seen: str
    pairs: int
    example_case: str
    example_style: str
    issue: str | None = None
    note: str | None = None

    @property
    def key(self) -> tuple[str, str]:
        return (self.oracle, self.signature)


@dataclass
class Ledger:
    entries: dict[tuple[str, str], Entry] = field(default_factory=dict)

    @staticmethod
    def load(path: str) -> "Ledger":
        file = Path(path)
        if not file.exists():
            return Ledger()
        raw = yaml.safe_load(file.read_text()) or {}
        entries = [Entry(**item) for item in raw.get("known_failures", [])]
        return Ledger({entry.key: entry for entry in entries})

    def save(self, path: str) -> None:
        items = []
        for entry in sorted(self.entries.values(), key=lambda e: e.key):
            item = {k: v for k, v in entry.__dict__.items() if v is not None}
            items.append(item)
        Path(path).write_text(yaml.safe_dump({"known_failures": items}, sort_keys=False, width=10000))

    def known(self, oracle: str, signature: str) -> Entry | None:
        return self.entries.get((oracle, signature))


def observed_failures(findings_path: str) -> dict[tuple[str, str], dict]:
    """Violations the baseline binary shows: existing ones and those a PR fixes."""
    observed: dict[tuple[str, str], dict] = {}
    with open(findings_path) as handle:
        for line in handle:
            record = json.loads(line)
            if record["outcome"] not in ("existing", "fix"):
                continue
            key = (record["oracle"], record["signature"])
            slot = observed.setdefault(key, {"pairs": 0, "case": record["case"], "style": record["style"]})
            slot["pairs"] += 1
    return observed


def update(ledger: Ledger, observed: dict[tuple[str, str], dict], revision: str) -> dict[tuple[str, str], EntryState]:
    states: dict[tuple[str, str], EntryState] = {}
    for key, seen in observed.items():
        entry = ledger.entries.get(key)
        if entry is None:
            ledger.entries[key] = Entry(key[0], key[1], revision, revision, seen["pairs"], seen["case"], seen["style"])
            states[key] = EntryState.NEW
        else:
            entry.last_seen = revision
            entry.pairs = seen["pairs"]
            entry.example_case, entry.example_style = seen["case"], seen["style"]
            states[key] = EntryState.STILL_PRESENT
    for key in ledger.entries.keys() - observed.keys():
        states[key] = EntryState.NOT_OBSERVED
    return states
