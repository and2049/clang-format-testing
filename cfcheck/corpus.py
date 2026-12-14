from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator
from pathlib import Path

from . import generator
from .model import Case

CPP_SUFFIXES = (".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".hh")
MAX_FILE_BYTES = 400_000


def _tracked_files(root: Path) -> list[str] | None:
    try:
        listing = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return listing.stdout.splitlines()


def evenly_spaced(names: list[str], limit: int | None) -> list[str]:
    if limit is None or len(names) <= limit:
        return names
    return [names[index * len(names) // limit] for index in range(limit)]


def directory_cases(root: str, prefixes: tuple[str, ...] = (), label: str | None = None, max_files: int | None = None) -> Iterator[Case]:
    base = Path(root).expanduser().resolve()
    relative = _tracked_files(base)
    if relative is None:
        relative = [str(p.relative_to(base)) for p in sorted(base.rglob("*")) if p.is_file()]
    selected = sorted(n for n in relative if n.endswith(CPP_SUFFIXES) and (not prefixes or n.startswith(prefixes)))
    for name in evenly_spaced(selected, max_files):
        path = base / name
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        yield Case(f"file:{label or base.name}/{name}", name, text)


class CorpusError(RuntimeError):
    pass


def load_projects(projects_file: str) -> dict[str, dict]:
    return json.loads(Path(projects_file).read_text())["projects"]


def _git(directory: Path, *args: str) -> None:
    process = subprocess.run(["git", "-C", str(directory), *args], capture_output=True, text=True)
    if process.returncode != 0:
        raise CorpusError(f"git {' '.join(args)} failed in {directory.name}: {process.stderr.strip()[:300]}")


def fetch_projects(projects_file: str, destination: str) -> list[str]:
    """Checks out every project at its pinned commit. Returns the names fetched."""
    fetched = []
    for name, project in load_projects(projects_file).items():
        directory = Path(destination) / name
        marker = directory / ".cfcheck-commit"
        if marker.exists() and marker.read_text().strip() == project["commit"]:
            continue
        if not (directory / ".git").exists():
            directory.mkdir(parents=True, exist_ok=True)
            _git(directory, "init", "--quiet")
            _git(directory, "remote", "add", "origin", project["url"])
        if project.get("sparse_checkout"):
            _git(directory, "sparse-checkout", "set", "--cone", *project["sparse_checkout"])
        _git(directory, "fetch", "--quiet", "--depth=1", "--filter=blob:none", "origin", project["commit"])
        _git(directory, "checkout", "--quiet", "--detach", "FETCH_HEAD")
        marker.write_text(project["commit"] + "\n")
        fetched.append(name)
    return fetched


def project_cases(projects_file: str, destination: str) -> Iterator[Case]:
    for name, project in load_projects(projects_file).items():
        directory = Path(destination) / name
        marker = directory / ".cfcheck-commit"
        if not marker.exists() or marker.read_text().strip() != project["commit"]:
            raise CorpusError(f"project {name} is not checked out at its pinned commit; run `cfcheck corpus fetch` first")
        prefixes = tuple(prefix.rstrip("/") + "/" for prefix in project.get("sparse_checkout", ()))
        yield from directory_cases(str(directory), prefixes, name, project.get("max_files"))


def parse_source(spec: str) -> Iterator[Case]:
    """`dir:PATH[:PREFIX,PREFIX...]`, `projects:FILE:CHECKOUT_DIR` or
    `gen:macros-ns:FIRST_SEED:COUNT`."""
    kind, _, rest = spec.partition(":")
    if kind == "projects":
        projects_file, _, destination = rest.partition(":")
        return project_cases(projects_file, destination or "work/corpus")
    if kind == "dir":
        path, _, prefixes = rest.partition(":")
        return directory_cases(path, tuple(p for p in prefixes.split(",") if p))
    if kind == "gen":
        name, first, count = rest.split(":")
        if name != "macros-ns":
            raise ValueError(f"unknown generator {name!r}")
        return (generator.generate(seed) for seed in range(int(first), int(first) + int(count)))
    raise ValueError(f"unknown corpus source {spec!r}")
