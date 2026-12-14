from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..model import Case, Finding, RunResult, Severity, Style
from ..runner import Formatter


@dataclass(frozen=True)
class Context:
    formatter: Formatter
    case: Case
    style: Style
    config: dict


class Oracle(Protocol):
    name: str
    needs_successful_run: bool

    def check(self, context: Context, result: RunResult) -> list[Finding]: ...


def abstain(oracle: str, reason: str) -> Finding:
    return Finding(oracle, reason, "", Severity.ABSTAIN)


def all_oracles() -> list[Oracle]:
    from .crash import CrashOracle
    from .format_off import FormatOffOracle
    from .idempotence import IdempotenceOracle
    from .namespace_comments import NamespaceCommentOracle
    from .tokens import TokenPreservationOracle

    return [CrashOracle(), IdempotenceOracle(), TokenPreservationOracle(), FormatOffOracle(), NamespaceCommentOracle()]
