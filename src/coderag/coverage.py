"""Every file of a repository: how it is processed, or why it is left out (S23).

The walk sees every file. A folder that only holds what a tool made (the version control's own
data, a virtual environment, caches) is recorded as one entry, not file by file. Python files are
judged by the same rules as the scanner (`coderag.scan`), so the files of the `code` tier are
exactly the files the code index is made from; Markdown files are the `docs` tier unless they are
a translation or a changelog. Nothing is left out without a reason.
"""

import hashlib
import os
from collections import Counter
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

from coderag.scan import PRUNED_DIR_NAMES, IncludedFile, load_gitignore, scan

# Folders whose content a tool made: one entry each.
TOOL_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "build",
        "dist",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)
# The language folders of a translated documentation (`docs/<code>/` next to `docs/en/`).
TRANSLATION_CODES: frozenset[str] = frozenset(
    "ar az bg bn bs ca cs da de el es et fa fi fr he hi hr hu hy id is it ja ka kk ko lt lv mk mn "
    "ms nl no pl pt pt-br ro ru sk sl sq sr sv sw ta te th tr uk ur uz vi zh zh-hans zh-hant "
    "zh-tw".split()
)
CHANGELOG_STEMS: frozenset[str] = frozenset({"release-notes", "changelog", "changes", "history"})
DOC_SUFFIXES: frozenset[str] = frozenset({".md"})


class Tier(StrEnum):
    CODE = "code"
    DOCS = "docs"
    EXCLUDED = "excluded"


class Language(StrEnum):
    PYTHON = "python"
    MARKDOWN = "markdown"


class Adapter(StrEnum):
    """What reads a file of a language. The contract of adapters comes with S25."""

    PYTHON_AST = "python-ast"
    MARKDOWN_SECTIONS = "markdown-sections"


class Reason(StrEnum):
    TOOL_DIRECTORY = "tool_directory"
    PRUNED_DIR = "pruned_dir"
    SYMLINK = "symlink"
    GITIGNORED = "gitignored"
    TOO_LARGE = "too_large"
    UNREADABLE = "unreadable"
    TRANSLATION = "translation"
    CHANGELOG = "changelog"
    UNSUPPORTED_LANGUAGE = "unsupported_language"
    TESTS_LEFT_OUT = "tests_left_out"  # indexed with --no-tests
    NOT_INDEXED = "not_indexed"  # documentation new since it was last indexed


@dataclass(frozen=True, slots=True)
class FileCoverage:
    path: str  # relative to the repository root, "/" separated; a folder ends with "/"
    tier: Tier
    reason: Reason | None = None  # only, and always, for an excluded file
    language: Language | None = None
    adapter: Adapter | None = None
    size_bytes: int | None = None
    sha256: str | None = None  # of the files of the docs tier: what was indexed
    chunks: int = 0

    def __post_init__(self) -> None:
        if (self.tier is Tier.EXCLUDED) != (self.reason is not None):
            raise ValueError(f"{self.path}: excluded files, and only they, have a reason")


def _language_of(name: str) -> Language | None:
    if name.endswith(".py"):
        return Language.PYTHON
    if Path(name).suffix.lower() in DOC_SUFFIXES:
        return Language.MARKDOWN
    return None


def is_translation(root: Path, path: str) -> bool:
    """Whether a file belongs to a translated copy of the English documentation."""
    parts = path.split("/")
    return (
        len(parts) > 2
        and parts[0] == "docs"
        and parts[1].lower() in TRANSLATION_CODES
        and (root / "docs" / "en").is_dir()
    )


def is_changelog(path: str) -> bool:
    return Path(path).stem.lower() in CHANGELOG_STEMS


def cover(root: Path, max_file_size_bytes: int) -> list[FileCoverage]:
    """One entry for every file of the repository (and every tool folder), sorted by path."""
    scanned = scan(root, max_file_size_bytes)
    code = {file.path: file for file in scanned.included}
    excluded_code = {file.path: Reason(file.reason.value) for file in scanned.excluded}
    gitignore = load_gitignore(root)
    entries: list[FileCoverage] = [
        FileCoverage(f"{folder}/", Tier.EXCLUDED, Reason.UNREADABLE)
        for folder in scanned.unreadable_dirs
    ]

    def judge(file: Path, relative: str, pruned: bool) -> FileCoverage:
        language = _language_of(file.name)
        excluded = FileCoverage(
            relative, Tier.EXCLUDED, Reason.UNSUPPORTED_LANGUAGE, language=language
        )
        if pruned:
            return replace(excluded, reason=Reason.PRUNED_DIR)
        if relative in code:
            found: IncludedFile = code[relative]
            return FileCoverage(
                relative,
                Tier.CODE,
                language=Language.PYTHON,
                adapter=Adapter.PYTHON_AST,
                size_bytes=found.size_bytes,
            )
        if relative in excluded_code:
            return replace(excluded, reason=excluded_code[relative])
        if os.path.islink(file):
            return replace(excluded, reason=Reason.SYMLINK)
        if gitignore.match_file(relative):
            return replace(excluded, reason=Reason.GITIGNORED)
        if language is not Language.MARKDOWN:
            return excluded
        if is_translation(root, relative):
            return replace(excluded, reason=Reason.TRANSLATION)
        if is_changelog(relative):
            return replace(excluded, reason=Reason.CHANGELOG)
        try:
            size = file.stat().st_size
            if size > max_file_size_bytes:
                return replace(excluded, reason=Reason.TOO_LARGE, size_bytes=size)
            data = file.read_bytes()
        except OSError:
            return replace(excluded, reason=Reason.UNREADABLE)
        return FileCoverage(
            relative,
            Tier.DOCS,
            language=Language.MARKDOWN,
            adapter=Adapter.MARKDOWN_SECTIONS,
            size_bytes=size,
            sha256=hashlib.sha256(data).hexdigest(),
        )

    for folder, names, files in os.walk(root, followlinks=False):
        current = Path(folder)
        kept = []
        for name in names:
            if name in TOOL_DIR_NAMES:
                relative = (current / name).relative_to(root).as_posix()
                entries.append(FileCoverage(f"{relative}/", Tier.EXCLUDED, Reason.TOOL_DIRECTORY))
            else:
                kept.append(name)
        names[:] = kept
        above = current.relative_to(root).parts
        pruned = any(part in PRUNED_DIR_NAMES for part in above)
        for name in files:
            file = current / name
            entries.append(judge(file, file.relative_to(root).as_posix(), pruned))
    return sorted(entries, key=lambda entry: entry.path)


def summary(entries: list[FileCoverage]) -> dict[str, int]:
    """Files per tier and, for the excluded ones, per reason: `code`, `excluded:translation` ..."""
    counts: Counter[str] = Counter()
    for entry in entries:
        counts[entry.tier.value if entry.reason is None else f"excluded:{entry.reason.value}"] += 1
    return dict(sorted(counts.items()))
