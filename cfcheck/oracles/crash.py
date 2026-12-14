from __future__ import annotations

import re

from ..model import Finding, RunResult, RunStatus
from . import Context

_ASSERTION_MACOS = re.compile(r"Assertion failed: \((.*?)\), function \S+, file (\S+?), line \d+")
_ASSERTION_GLIBC = re.compile(r"(\S+?):\d+: .*: Assertion `(.*?)' failed")
_UNREACHABLE = re.compile(r"UNREACHABLE executed at (\S+?):\d+")


def _basename(path: str) -> str:
    return re.split(r"[/\\]", path)[-1]


def failure_signature(result: RunResult) -> str:
    """Names a failure the same way on every platform, so that a ledger
    written on one host matches runs on another."""
    macos = _ASSERTION_MACOS.search(result.stderr)
    if macos:
        return f"assert:{_basename(macos.group(2))}:{macos.group(1)}"
    glibc = _ASSERTION_GLIBC.search(result.stderr)
    if glibc:
        return f"assert:{_basename(glibc.group(1))}:{glibc.group(2)}"
    unreachable = _UNREACHABLE.search(result.stderr)
    if unreachable:
        return f"unreachable:{_basename(unreachable.group(1))}"
    if result.status is RunStatus.CRASH:
        return f"signal:{-result.returncode}"
    if result.status is RunStatus.TIMEOUT:
        return "timeout"
    first_line = next((line for line in result.stderr.splitlines() if line.strip()), "")
    return f"exit:{result.returncode}:{re.sub(r'[0-9]+', 'N', first_line)[:80]}"


class CrashOracle:
    name = "no-failure"
    needs_successful_run = False

    def check(self, context: Context, result: RunResult) -> list[Finding]:
        if result.ok:
            return []
        return [Finding(self.name, failure_signature(result), result.stderr[:2000])]
