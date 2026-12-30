"""Are the index and the graph made the same way after a change that should not matter? (S25)

`eval.parity` measures search, context and answers from the stored index and graph, so it cannot
see a change in the code that makes them. `dump` runs that code over registered repositories and
writes everything it makes into a folder: every chunk with all its fields, its embedding text and
its payload, the sections of the documentation, every row of the symbol graph and the record of
every file. `compare` puts two such folders side by side, line by line. Nothing is embedded, sent
or written anywhere else.

Two tables of the graph are left out (rule of sprint 26, eval/README.md): `meta` and `readers` say
which version of the program made the file, not what the repository holds.

    python -m coderag.eval.makers dump --out data/out/s25/makers-before
    python -m coderag.eval.makers compare data/out/s25/makers-before data/out/s25/makers-after
"""

import argparse
import json
import sqlite3
import sys
from collections.abc import Iterable, Sequence
from itertools import zip_longest
from pathlib import Path
from typing import Any

from coderag.chunking.model import Chunk
from coderag.config import Settings
from coderag.embed.text import embedding_text
from coderag.graph.build import build_graph, repository_revision
from coderag.graph.schema import open_graph
from coderag.index.store import payload_for
from coderag.repos import open_repo
from coderag.service.repository import Sources, read_sources

REPOS = ("fastapi", "click")
LEFT_OUT = frozenset({"meta", "readers"})  # tables about the graph file, not the repository
_PLAIN = (
    "id",
    "path",
    "kind",
    "qualname",
    "start_line",
    "end_line",
    "text",
    "context",
    "is_test",
    "has_error",
    "defined_names",
    "part",
    "part_count",
    "signature",
    "docstring",
    "decorators",
    "imports",
    "calls",
    "includes",
)
_ROUTE = ("method", "path", "handler", "receiver", "line")
_DEPENDENCY = ("kind", "target", "via", "line")


def _record(chunk: Chunk, model: str) -> dict[str, Any]:
    """One chunk with everything made of it. The fields are named here, not taken from the class,
    so that the record says the same when the class is built differently."""
    text = embedding_text(chunk)
    return {
        **{name: getattr(chunk, name) for name in _PLAIN},
        "routes": [[getattr(route, name) for name in _ROUTE] for route in chunk.routes],
        "dependencies": [[getattr(d, name) for name in _DEPENDENCY] for d in chunk.dependencies],
        "embedding_text": text,
        "payload": payload_for(chunk, text, model),
    }


def _write(path: Path, records: Iterable[Any]) -> int:
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count


def _tables(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
    return [name for (name,) in rows if name not in LEFT_OUT]


def dump_sources(sources: Sources, model: str, out: Path) -> dict[str, int]:
    """Everything made of one repository, a file per kind; the number of lines of each."""
    out.mkdir(parents=True, exist_ok=True)
    counts = {
        "chunks": _write(out / "chunks.jsonl", (_record(c, model) for c in sources.code)),
        "sections": _write(out / "sections.jsonl", (_record(c, model) for c in sources.documents)),
        "files": _write(
            out / "files.jsonl",
            (
                [e.path, e.tier, e.reason, e.language, e.adapter, e.size_bytes, e.sha256, e.chunks]
                for e in sources.coverage
            ),
        ),
    }
    database = out / "graph.tmp"
    build_graph(sources.files, database, source=repository_revision(sources.root))
    connection = open_graph(database)
    try:
        for table in _tables(connection):
            rows = connection.execute(f"SELECT * FROM {table} ORDER BY rowid")
            counts[f"graph.{table}"] = _write(out / f"graph.{table}.jsonl", rows)
    finally:
        connection.close()
        database.unlink()
    return counts


def compare(before: Path, after: Path, shown: int = 5) -> tuple[int, list[str]]:
    """(lines compared, what differs) of two dumps."""
    names = {p.relative_to(folder) for folder in (before, after) for p in folder.rglob("*.jsonl")}
    differences = [] if names else [f"{before} and {after} hold nothing"]
    lines = 0
    for name in sorted(names):
        a, b = before / name, after / name
        if not a.is_file() or not b.is_file():
            if (a if a.is_file() else b).stat().st_size == 0:
                continue  # a table that is new, or gone, and held nothing
            differences.append(f"{name.as_posix()}: only in one dump")
            continue
        found = []
        with a.open(encoding="utf-8") as left, b.open(encoding="utf-8") as right:
            for number, pair in enumerate(zip_longest(left, right), start=1):
                lines += 1
                if pair[0] != pair[1]:
                    found.append(number)
        if found:
            numbers = ", ".join(str(n) for n in found[:shown])
            differences.append(f"{name.as_posix()}: {len(found)} lines differ (line {numbers} ...)")
    return lines, differences


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.makers", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("dump", help="write what is made of the repositories")
    make.add_argument("--out", type=Path, required=True)
    make.add_argument("--repo", action="append", help="default: fastapi and click")
    both = commands.add_parser("compare", help="compare two dumps")
    both.add_argument("before", type=Path)
    both.add_argument("after", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.command == "dump":
        if arguments.out.exists() and any(arguments.out.iterdir()):
            print(f"{arguments.out} is not empty", file=sys.stderr)
            return 2
        for repo in arguments.repo or REPOS:
            settings = open_repo(Settings(), repo)
            counts = dump_sources(
                read_sources(settings), settings.voyage_model, arguments.out / repo
            )
            print(f"{repo}: " + ", ".join(f"{name} {count}" for name, count in counts.items()))
        return 0
    lines, differences = compare(arguments.before, arguments.after)
    for line in differences:
        print(line)
    print(f"{lines} lines compared, {len(differences)} files differ")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
