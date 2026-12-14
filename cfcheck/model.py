from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import yaml


@dataclass(frozen=True)
class Case:
    case_id: str
    filename: str
    text: str
    style_overlay: tuple[tuple[str, Any], ...] = ()


@dataclass(frozen=True)
class Style:
    style_id: str
    options: tuple[tuple[str, Any], ...]

    @staticmethod
    def from_dict(style_id: str, options: dict[str, Any]) -> "Style":
        return Style(style_id, tuple((k, freeze(v)) for k, v in options.items()))

    def with_overlay(self, overlay: tuple[tuple[str, Any], ...]) -> "Style":
        if not overlay:
            return self
        merged = dict(self.options)
        merged.update(overlay)
        return Style(self.style_id, tuple(merged.items()))

    def to_yaml(self) -> str:
        options = {k: _thaw(v) for k, v in self.options}
        return yaml.safe_dump(options, sort_keys=False, width=10000)

    def digest(self) -> str:
        return hashlib.sha256(self.to_yaml().encode()).hexdigest()[:12]


def freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return tuple((k, freeze(v)) for k, v in value.items())
    if isinstance(value, list):
        return ("__list__", tuple(freeze(v) for v in value))
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, tuple):
        if len(value) == 2 and value[0] == "__list__":
            return [_thaw(v) for v in value[1]]
        return {k: _thaw(v) for k, v in value}
    return value


class RunStatus(Enum):
    OK = "ok"
    CRASH = "crash"
    ERROR_EXIT = "error-exit"
    TIMEOUT = "timeout"


@dataclass(frozen=True)
class RunResult:
    status: RunStatus
    returncode: int
    output: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.status is RunStatus.OK


class Severity(Enum):
    VIOLATION = "violation"
    ABSTAIN = "abstain"


@dataclass(frozen=True)
class Finding:
    oracle: str
    signature: str
    detail: str
    severity: Severity = Severity.VIOLATION
    count: int = 1


class Outcome(Enum):
    REGRESSION = "regression"
    FIX = "fix"
    EXISTING = "existing"
    UNCLASSIFIED_CHANGE = "unclassified-change"


@dataclass
class CaseReport:
    case_id: str
    style_id: str
    outputs_differ: bool
    outcomes: list[tuple[Outcome, Finding]] = field(default_factory=list)
    abstentions: list[str] = field(default_factory=list)
    artifact_dir: str | None = None
