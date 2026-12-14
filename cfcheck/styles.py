from __future__ import annotations

import random
from pathlib import Path

import yaml

from .model import Style

PRESETS = ("LLVM", "Google", "Chromium", "Mozilla", "WebKit", "Microsoft", "GNU")

_CHOICES: tuple[tuple[float, str, tuple], ...] = (
    (0.6, "BreakBeforeBraces", ("Attach", "Linux", "Mozilla", "Stroustrup", "Allman", "Whitesmiths", "GNU", "WebKit")),
    (0.5, "NamespaceIndentation", ("None", "Inner", "All")),
    (0.3, "CompactNamespaces", (True, False)),
    (0.5, "FixNamespaceComments", (True, True, True, False)),
    (0.5, "ShortNamespaceLines", (0, 0, 1, 3, 10)),
    (0.3, "SeparateDefinitionBlocks", ("Leave", "Always", "Never")),
    (0.3, "WrapNamespaceBodyWithEmptyLines", ("Never", "Always", "Leave")),
    (0.2, "AllowShortNamespacesOnASingleLine", (True, False)),
    (0.3, "AllowShortFunctionsOnASingleLine", ("None", "Empty", "Inline", "All")),
    (0.3, "AllowShortBlocksOnASingleLine", ("Never", "Empty", "Always")),
    (0.3, "AllowShortIfStatementsOnASingleLine", ("Never", "WithoutElse", "AllIfsAndElse")),
    (0.3, "ColumnLimit", (0, 40, 60, 120)),
    (0.3, "IndentWidth", (2, 4, 8)),
    (0.2, "MaxEmptyLinesToKeep", (0, 1, 3)),
    (0.2, "SpacesBeforeTrailingComments", (0, 1, 2, 4)),
    (0.15, "IndentCaseLabels", (True, False)),
    (0.15, "PointerAlignment", ("Left", "Right", "Middle")),
    (0.15, "BinPackArguments", (True, False)),
    (0.1, "IndentPPDirectives", ("None", "AfterHash", "BeforeHash")),
    (0.1, "LineEnding", ("LF", "CRLF")),
    (0.1, "InsertBraces", (True,)),
    (0.1, "ReflowComments", ("Never", "Always")),
)


def presets(names: list[str]) -> list[Style]:
    return [Style.from_dict(f"preset:{name}", {"BasedOnStyle": name}) for name in names]


def from_directory(directory: str) -> list[Style]:
    styles = []
    for path in sorted(Path(directory).glob("*.yaml")):
        options = yaml.safe_load(path.read_text()) or {}
        styles.append(Style.from_dict(f"file:{path.stem}", options))
    return styles


def random_styles(seed: int, count: int) -> list[Style]:
    styles = []
    for index in range(count):
        rng = random.Random(f"{seed}:{index}")
        options: dict = {"BasedOnStyle": rng.choice(PRESETS)}
        for probability, key, values in _CHOICES:
            if rng.random() < probability:
                options[key] = rng.choice(values)
        styles.append(Style.from_dict(f"random:{seed}:{index}", options))
    return styles
