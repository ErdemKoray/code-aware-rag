"""Keep the symbol graph in step with the repository (decision J7).

The graph is built whole: a call is resolved through the imports and the bases of other files, so
the rows of one file cannot be taken out and put back without re-resolving what points into them.
Rebuilding is cheap (a couple of seconds for FastAPI) and always right, so the sync is: compare
the files the graph holds (path and sha256) with the files of the repository, and when they differ
build the graph again, into a new file that replaces the old one only when it is complete. What
a deleted file had in the graph (its symbols, its calls, the calls that pointed into it) is gone
with it, and a file that changed brings the calls into it up to date.
"""

import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from coderag.graph.build import SourceFile, build_graph
from coderag.graph.schema import SchemaVersionError, open_graph


@dataclass(frozen=True, slots=True)
class GraphSync:
    status: str  # "created", "rebuilt" or "unchanged"
    files_added: int
    files_changed: int
    files_removed: int


def _stored(db_path: Path) -> dict[str, str] | None:
    """{path: sha256} of the files in the graph, or None when there is no usable graph."""
    try:
        connection = open_graph(db_path)
    except (FileNotFoundError, SchemaVersionError):
        return None
    try:
        return dict(connection.execute("SELECT path, sha256 FROM files"))
    finally:
        connection.close()


def graph_difference(files: Sequence[SourceFile], db_path: Path) -> GraphSync:
    """How the graph at db_path differs from the files; nothing is changed."""
    now = {file.path: hashlib.sha256(file.source).hexdigest() for file in files}
    stored = _stored(db_path)
    if stored is None:
        return GraphSync("created", len(now), 0, 0)
    added = len(now.keys() - stored.keys())
    removed = len(stored.keys() - now.keys())
    changed = sum(1 for path in now.keys() & stored.keys() if now[path] != stored[path])
    status = "unchanged" if not (added or removed or changed) else "rebuilt"
    return GraphSync(status, added, changed, removed)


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
