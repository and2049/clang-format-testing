"""Builds a baseline clang-format at the tip of main and, optionally, a second
binary with a change applied on top: a pull request's diff or a local patch.

The source tree is a shallow, sparse clone owned by the work directory. Test
and documentation paths of the change are not applied."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

LLVM_URL = "https://github.com/llvm/llvm-project.git"
PR_DIFF_URL = "https://github.com/llvm/llvm-project/pull/{number}.diff"
SPARSE_PATHS = ("llvm", "clang", "mlir", "libc", "cmake", "third-party")
PATCH_FILTER = (
    "--exclude=*/unittests/*",
    "--exclude=*/test/*",
    "--exclude=*/docs/*",
    "--exclude=*.rst",
    "--exclude=*.md",
    "--include=clang/*",
    "--include=llvm/*",
)


@dataclass(frozen=True)
class Manifest:
    base_sha: str
    base_binary: str
    change: str | None
    change_digest: str | None
    pr_binary: str | None


class BuildError(RuntimeError):
    pass


def _git(directory: Path, *args: str) -> str:
    process = subprocess.run(["git", "-C", str(directory), *args], capture_output=True, text=True)
    if process.returncode != 0:
        raise BuildError(f"git {' '.join(args)} failed: {process.stderr.strip()}")
    return process.stdout.strip()


def _ninja(build_dir: Path, jobs: int, log: Path) -> None:
    with log.open("w") as handle:
        process = subprocess.run(["ninja", "-C", str(build_dir), f"-j{jobs}", "clang-format"], stdout=handle, stderr=subprocess.STDOUT)
    if process.returncode != 0:
        errors = [line for line in log.read_text(errors="replace").splitlines() if " error: " in line][:5]
        root = str(build_dir.parent) + "/"
        quoted = "".join("\n  " + line.replace(root, "")[:300] for line in errors)
        raise BuildError(f"the build failed; the log is {log.name} in the work directory{quoted}")


def _configure(source: Path, build_dir: Path, log: Path) -> None:
    command = [
        "cmake",
        "-G",
        "Ninja",
        "-S",
        str(source / "llvm"),
        "-B",
        str(build_dir),
        "-DCMAKE_BUILD_TYPE=Release",
        "-DLLVM_ENABLE_ASSERTIONS=ON",
        "-DLLVM_ENABLE_PROJECTS=clang",
        "-DLLVM_TARGETS_TO_BUILD=host",
        "-DLLVM_INCLUDE_BENCHMARKS=OFF",
        "-DLLVM_INCLUDE_EXAMPLES=OFF",
        "-DLLVM_INCLUDE_TESTS=OFF",
    ]
    launcher = shutil.which("sccache") or shutil.which("ccache")
    if launcher:
        command += [f"-DCMAKE_C_COMPILER_LAUNCHER={launcher}", f"-DCMAKE_CXX_COMPILER_LAUNCHER={launcher}"]
    with log.open("w") as handle:
        process = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT)
    if process.returncode != 0:
        raise BuildError(f"cmake failed; the log is {log.name} in the work directory")


def _prepare_source(source: Path, url: str, remote: str) -> str:
    if not source.exists():
        source.mkdir(parents=True)
        _git(source, "init", "--quiet")
        _git(source, "remote", "add", remote, url)
    elif _git(source, "status", "--porcelain", "--untracked-files=no"):
        raise BuildError("the source tree has local changes; refusing to overwrite them")
    _git(source, "sparse-checkout", "set", "--cone", *SPARSE_PATHS)
    _git(source, "fetch", "--depth=1", "--filter=blob:none", remote, "main")
    base_sha = _git(source, "rev-parse", "FETCH_HEAD")
    _git(source, "checkout", "--quiet", "--detach", base_sha)
    return base_sha


def download_pr_diff(number: int) -> str:
    request = urllib.request.Request(PR_DIFF_URL.format(number=number), headers={"User-Agent": "cfcheck"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as error:
        raise BuildError(f"could not download the diff of pull request {number}: {error}") from error


def apply_change(source: Path, patch_file: Path) -> None:
    process = subprocess.run(
        ["git", "-C", str(source), "apply", "--whitespace=nowarn", *PATCH_FILTER, str(patch_file)], capture_output=True, text=True
    )
    if process.returncode != 0:
        raise BuildError(f"the change does not apply to the current main: {process.stderr.strip()[:500]}")
    if not _git(source, "status", "--porcelain", "--untracked-files=all"):
        raise BuildError("the change has no source changes under clang/ or llvm/ outside tests and documentation")


def build(work_dir: str, pr_number: int | None, patch: str | None, jobs: int, url: str = LLVM_URL, remote: str = "origin") -> Manifest:
    if pr_number is not None and patch is not None:
        raise BuildError("give either a pull request number or a patch, not both")
    work = Path(work_dir)
    source, build_dir, binaries = work / "src", work / "build", work / "bin"
    binaries.mkdir(parents=True, exist_ok=True)

    change = None
    diff_text = None
    if pr_number is not None:
        change = f"pr{pr_number}"
        diff_text = download_pr_diff(pr_number)
    elif patch is not None:
        change = "patch-" + Path(patch).stem
        diff_text = Path(patch).read_text()
    digest = hashlib.sha256(diff_text.encode()).hexdigest()[:12] if diff_text is not None else None

    base_sha = _prepare_source(source, url, remote)
    base_binary = binaries / f"clang-format-{base_sha[:12]}"
    pr_binary = binaries / f"clang-format-{base_sha[:12]}-{change}-{digest}" if change else None
    manifest = Manifest(base_sha, str(base_binary), change, digest, str(pr_binary) if pr_binary else None)

    if not (base_binary.exists() and (pr_binary is None or pr_binary.exists())):
        if not (build_dir / "build.ninja").exists():
            _configure(source, build_dir, work / "configure.log")
        built = build_dir / "bin" / "clang-format"
        if not base_binary.exists():
            _ninja(build_dir, jobs, work / "build-base.log")
            shutil.copy2(built, base_binary)
        if pr_binary is not None and not pr_binary.exists():
            assert diff_text is not None
            patch_file = work / "change.patch"
            patch_file.write_text(diff_text if diff_text.endswith("\n") else diff_text + "\n")
            try:
                apply_change(source, patch_file)
                _ninja(build_dir, jobs, work / "build-pr.log")
                shutil.copy2(built, pr_binary)
            finally:
                _git(source, "reset", "--quiet", "--hard", base_sha)
                _git(source, "clean", "--quiet", "-fd", "--", "clang", "llvm")

    (work / "manifest.json").write_text(json.dumps(asdict(manifest), indent=1))
    return manifest
