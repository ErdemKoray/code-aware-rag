"""Is what is stored still what the readers of today would make? (S26)

The manifests and the graph keep which reader, in which version, read every file. When the reader of
a file has another version now, or another reader takes the file, what is stored about it may be
wrong although the file did not change. A search still works; it says so until `rag index` has read
the files again. Reading again is not done here: it can cost embedding tokens.
"""

import sqlite3
from collections import Counter
from contextlib import closing
from functools import cache, lru_cache
from pathlib import Path

from coderag.adapters.contract import LanguageAdapter
from coderag.adapters.registry import adapter_for, reader_for
from coderag.adapters.versions import Reader, reader_of
from coderag.config import Settings

_IN_MANIFEST = "SELECT path, reader, version FROM readers"
_IN_GRAPH = "SELECT f.path, r.reader, r.version FROM readers r JOIN files f ON f.id = r.file_id"


@lru_cache(maxsize=64)
def _stored(path: Path, query: str, holds: str, stamp: tuple[int, int]) -> dict[str, Reader] | None:
    """{file: reader} of a manifest or a graph; None when it holds something and does not say.
    `stamp` (time and size of the file) makes a new version of it another question."""
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as connection:
        try:
            tables = {
                name
                for (name,) in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if holds not in tables:
                return {}
            if "readers" in tables:
                found = {
                    file: Reader(name, version) for file, name, version in connection.execute(query)
                }
                if found:
                    return found
            empty = connection.execute(f"SELECT 1 FROM {holds} LIMIT 1").fetchone() is None
        except sqlite3.DatabaseError:
            return {}  # not a file of ours, or being written: said where it is opened
    return {} if empty else None


def outdated_files(settings: Settings) -> Counter[str] | None:
    """How many files another version of their reader would read now, by the reader that read them;
    None when what is stored is from before that was kept."""

    @cache
    def version_of(adapter: LanguageAdapter) -> Reader:
        return reader_of(adapter, settings.max_chunk_bytes, masked=everything)

    everything = settings.repo_scope == "all"
    outdated: dict[str, str] = {}
    for path, query, holds in (
        (settings.manifest_path, _IN_MANIFEST, "chunks"),
        (settings.docs_manifest_path, _IN_MANIFEST, "chunks"),
        (settings.sections_manifest_path, _IN_MANIFEST, "chunks"),
        (settings.graph_db_path, _IN_GRAPH, "files"),
    ):
        try:
            stat = path.stat()
        except OSError:
            continue
        stored = _stored(path, query, holds, (stat.st_mtime_ns, stat.st_size))
        if stored is None:
            return None
        for file, reader in stored.items():
            adapter = reader_for(file)[1] if everything else adapter_for(file)
            if adapter is None or version_of(adapter) != reader:
                outdated[file] = reader.name
    return Counter(outdated.values())


def stale_warning(settings: Settings) -> str | None:
    """What a search must say when the index is out of date in this way; None when it is not."""
    found = outdated_files(settings)
    if found is not None and not found:
        return None
    if found is None:
        why = "it was made before the versions of the readers were kept"
    else:
        named = ", ".join(f"{count} by {name}" for name, count in sorted(found.items()))
        why = f"files were read by another version of their reader ({named})"
    return (
        f"the index of {settings.repo_id!r} is stale: {why}; "
        f"`rag index --repo {settings.repo_id}` reads them again"
    )
