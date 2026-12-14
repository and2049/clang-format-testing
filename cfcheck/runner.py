from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

import yaml

from .model import RunResult, RunStatus, Style

TIMEOUT_SECONDS = 120


@lru_cache(maxsize=None)
def binary_digest(binary: str) -> str:
    digest = hashlib.sha256()
    with open(binary, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


class Formatter:
    """Runs one clang-format binary, caching results on disk by content."""

    def __init__(self, binary: str, cache_dir: str | None):
        self.binary = str(Path(binary).resolve())
        self.digest = binary_digest(self.binary)
        self.cache_dir = Path(cache_dir) / self.digest if cache_dir else None
        self._configs: dict[str, dict] = {}

    def format(self, text: str, style: Style, filename: str, extra_args: tuple[str, ...] = ()) -> RunResult:
        style_yaml = style.to_yaml()
        key = hashlib.sha256("\0".join([style_yaml, filename, *extra_args, text]).encode()).hexdigest()
        cached = self._load(key)
        if cached is not None:
            return cached
        args = ["--assume-filename=" + filename, *extra_args]
        result = self._run(args, style_yaml, text.encode())
        if result.status is RunStatus.CRASH:
            result = self._confirm_crash(result, args, style_yaml, text.encode())
        self._store(key, result)
        return result

    def _confirm_crash(self, crash: RunResult, args: list[str], style_yaml: str, data: bytes) -> RunResult:
        """A crash only counts when it happens again; a process killed once by
        the host would otherwise be reported against one binary."""
        again = self._run(args, style_yaml, data)
        if again.status is RunStatus.CRASH:
            return again
        print(
            f"warning: {Path(self.binary).name} died with signal {-crash.returncode} once and not on a second run; using the second run",
            file=sys.stderr,
        )
        return again

    def effective_config(self, style: Style, filename: str) -> dict:
        style_yaml = style.to_yaml()
        key = style_yaml + "\0" + os.path.splitext(filename)[1]
        if key not in self._configs:
            result = self._run(["--assume-filename=" + filename, "-dump-config"], style_yaml, b"")
            self._configs[key] = (yaml.safe_load(result.output) or {}) if result.ok else {}
        return self._configs[key]

    def _run(self, args: list[str], style_yaml: str, data: bytes) -> RunResult:
        with tempfile.NamedTemporaryFile("w", suffix=".clang-format", delete=False) as config:
            config.write(style_yaml)
        try:
            process = subprocess.run(
                [self.binary, "--style=file:" + config.name, *args],
                input=data,
                capture_output=True,
                timeout=TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            return RunResult(RunStatus.TIMEOUT, -1, "", "timeout")
        finally:
            os.unlink(config.name)
        stderr = process.stderr.decode(errors="replace")
        output = process.stdout.decode(errors="replace")
        if process.returncode < 0:
            status = RunStatus.CRASH
        elif process.returncode != 0 or stderr.strip():
            status = RunStatus.ERROR_EXIT
        else:
            status = RunStatus.OK
        return RunResult(status, process.returncode, output, stderr)

    def _path(self, key: str) -> Path | None:
        return self.cache_dir / key[:2] / key if self.cache_dir else None

    def _load(self, key: str) -> RunResult | None:
        path = self._path(key)
        if path is None or not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        return RunResult(RunStatus(data["status"]), data["returncode"], data["output"], data["stderr"])

    def _store(self, key: str, result: RunResult) -> None:
        path = self._path(key)
        if path is None or result.status is RunStatus.TIMEOUT:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(
            json.dumps(
                {"status": result.status.value, "returncode": result.returncode, "output": result.output, "stderr": result.stderr}
            )
        )
        os.replace(temporary, path)
