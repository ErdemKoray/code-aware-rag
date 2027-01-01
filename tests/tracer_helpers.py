"""The tools of the tracer over a small repository on the disk, for its tests (S31)."""

import hashlib
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from coderag.graph.build import build_graph, read_repository
from coderag.graph.schema import open_graph
from coderag.tracer.chain import Chain, Seen
from coderag.tracer.edges import Edges
from coderag.tracer.files import RepoFiles
from coderag.tracer.tools import Place, Toolbox

SIZES = (500_000, 4_000)


def write(root: Path, files: dict[str, str]) -> Path:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8", newline="\n")
    return root


def sha(root: Path, path: str) -> str:
    return hashlib.sha256((root / path).read_bytes()).hexdigest()


def graph_of(root: Path, database: Path) -> sqlite3.Connection:
    build_graph(read_repository(root, *SIZES, "all"), database)
    return open_graph(database)


def nothing(query: str) -> Sequence[Place]:
    return []


def toolbox(
    root: Path,
    graph: sqlite3.Connection | None,
    *also: str,
    search=nothing,
    parts=(),
) -> Toolbox:
    """`also`: indexed files that the graph does not have, as the sections are."""
    indexed = {path: sha(root, path) for path in also}
    if graph is not None:
        indexed |= dict(graph.execute("SELECT path, sha256 FROM files").fetchall())
    chain = Chain(Seen(parts), Edges(graph) if graph is not None else None)
    return Toolbox(RepoFiles(root, indexed), graph, search, chain)
