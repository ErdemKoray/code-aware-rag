"""The files a tool may show: those of the index of one repository, always without their secrets.

A path is served only when it is, character for character, the path of an indexed file
(`service.source`). Files are masked here whatever the scope of the repository is, so the tools
never show more than the index of a repository of the scope `all` holds.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from coderag.service.errors import ServiceError
from coderag.service.source import as_text, read_file, split_lines, without_secrets


@dataclass(frozen=True, slots=True)
class Match:
    path: str
    line: int
    text: str


class RepoFiles:
    def __init__(self, root: Path, indexed: Mapping[str, str]) -> None:
        self._root = root
        self._indexed = indexed
        self._lines: dict[str, list[str]] = {}

    def lines(self, path: str) -> list[str]:
        """The lines of an indexed file; a `ServiceError` for anything else."""
        kept = self._lines.get(path)
        if kept is None:
            data = without_secrets(read_file(self._root, self._indexed, path), path)
            kept = self._lines[path] = split_lines(as_text(data))
        return kept

    def alike(self, path: str, limit: int = 5) -> list[str]:
        """Indexed files with the same file name, for a path that is not quite right."""
        name = PurePosixPath(path.replace("\\", "/")).name.lower()
        same = [one for one in self._indexed if PurePosixPath(one).name.lower() == name]
        return sorted(same)[:limit] if name else []

    def find(self, text: str, under: str = "", limit: int = 20) -> tuple[list[Match], int]:
        """The first lines that hold the text, whatever its case, and how many hold it. The masked
        lines are searched, so a secret cannot be found by trying."""
        wanted = text.encode("utf-8").lower()
        found: list[Match] = []
        count = 0
        for path in sorted(self._indexed):
            if not path.startswith(under):
                continue
            try:
                if path not in self._lines:
                    if wanted not in read_file(self._root, self._indexed, path).lower():
                        continue  # masking takes longer than looking
                lines = self.lines(path)
            except ServiceError:
                continue
            for number, line in enumerate(lines, start=1):
                if wanted in line.encode("utf-8").lower():
                    count += 1
                    if len(found) < limit:
                        found.append(Match(path, number, line))
        return found, count
