"""Keep the symbol graph in step with the repository (decision J7).

The graph is built whole: a call is resolved through the imports and the bases of other files, so
the rows of one file cannot be taken out and put back without re-resolving what points into them.
Rebuilding is cheap (a couple of seconds for FastAPI) and always right, so the sync is: compare
the files the graph holds (path and sha256) with the files of the repository, and when they differ
build the graph again, into a new file that replaces the old one only when it is complete. What
a deleted file had in the graph (its symbols, its calls, the calls that pointed into it) is gone
with it, and a file that changed brings the calls into it up to date. So does another
version of what reads a file (S26): the graph keeps it, and is built again when it differs. The
configuration files that decide where an import leads (S28) count like the others, and so does the
version of the linker that ties calls to endpoints (S30).
"""

import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from coderag import linking
from coderag.adapters.versions import Reader
from coderag.graph.build import SourceFile, build_graph
from coderag.graph.schema import SchemaVersionError, has_table, open_graph


@dataclass(frozen=True, slots=True)
class GraphSync:
    status: str  # "created", "rebuilt" or "unchanged"
    files_added: int
    files_changed: int
    files_removed: int
    files_outdated: int = 0  # the same file, read by another version of its reader
    links_outdated: bool = False  # made by another version of the linker


def readers_in(connection: sqlite3.Connection) -> dict[str, Reader]:
    """What read each file of a graph; empty for a graph from before that was kept."""
    if not has_table(connection, "readers"):
        return {}
    rows = connection.execute(
        "SELECT f.path, r.reader, r.version FROM readers r JOIN files f ON f.id = r.file_id"
    )
    return {path: Reader(name, version) for path, name, version in rows}


def _stored(db_path: Path) -> tuple[dict[str, str], dict[str, Reader], str | None] | None:
    """{path: sha256}, {path: reader} and the version of the linker of the graph, or None when
    there is no usable graph."""
    try:
        connection = open_graph(db_path)
    except (FileNotFoundError, SchemaVersionError):
        return None
    try:
        files = dict(connection.execute("SELECT path, sha256 FROM files"))
        if has_table(connection, "config_files"):
            files.update(connection.execute("SELECT path, sha256 FROM config_files"))
        row = connection.execute("SELECT value FROM meta WHERE key = 'linker'").fetchone()
        return files, readers_in(connection), row[0] if row is not None else None
    finally:
        connection.close()


def graph_difference(files: Sequence[SourceFile], db_path: Path) -> GraphSync:
    """How the graph at db_path differs from the files; nothing is changed."""
    now = {file.path: file.sha256 for file in files}
    found = _stored(db_path)
    if found is None:
        return GraphSync("created", len(now), 0, 0)
    stored, readers, linker = found
    added = len(now.keys() - stored.keys())
    removed = len(stored.keys() - now.keys())
    changed = sum(1 for path in now.keys() & stored.keys() if now[path] != stored[path])
    outdated = sum(
        1
        for file in files
        if not file.is_config
        and stored.get(file.path) == file.sha256
        and readers.get(file.path) != file.reader
    )
    relink = linker != str(linking.VERSION)
    differs = added or removed or changed or outdated or relink
    status = "rebuilt" if differs else "unchanged"
    return GraphSync(status, added, changed, removed, outdated, relink)


def sync_graph(files: Sequence[SourceFile], db_path: Path, *, source: str = "") -> GraphSync:
    """Bring the graph at db_path to the state of `files`, building it again if it differs."""
    difference = graph_difference(files, db_path)
    if difference.status == "unchanged":
        return difference
    temporary = db_path.with_name(db_path.name + ".tmp")
    try:
        build_graph(files, temporary, source=source)
        os.replace(temporary, db_path)
    finally:
        temporary.unlink(missing_ok=True)
    return difference
