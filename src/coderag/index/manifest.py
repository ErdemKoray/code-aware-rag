"""The index manifest: what the vector index was made from, chunk by chunk (decision J2).

A SQLite file next to the index. For every chunk in the collection it keeps

- `content_hash`: a fingerprint of the chunk's own text (the source lines);
- `embed_hash`: a fingerprint of the text the dense vector was made from, without the line range
  of its header (decision J3): it changes when the chunk, its class context or its imports change,
  and not when the chunk only moves to other lines;
- `text_hash`: a fingerprint of the full embedding text, line range included (what the payload of
  the point says);
- where the chunk is (path, name, kind, part, lines, is_test) and the id of its point.

And for every file that was indexed, what read it and in which version (`readers`, S26): when the
reader changes, the chunks stored may not be the ones it would make now.

`rag index` compares the chunks of the repository with these rows to decide what has to be
embedded, moved or removed, without reading the vectors. The manifest belongs to one collection and
one embedding model; another one is refused.

The vector index is the truth about what was embedded; the manifest is written after it, so that
after a crash the manifest can only be behind, never ahead. `index.pipeline` makes the two agree.
"""

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from coderag.adapters.versions import Reader
from coderag.chunking.model import Chunk
from coderag.index.store import embed_hash_of, point_id, text_hash

SCHEMA_VERSION = 1


class ManifestError(Exception):
    """The manifest file is not usable for this collection or model."""


@dataclass(frozen=True, slots=True)
class Entry:
    """One chunk of the index."""

    chunk_id: str
    point_id: str
    path: str
    qualname: str | None
    kind: str
    part: int
    content_hash: str
    embed_hash: str
    text_hash: str
    start_line: int
    end_line: int
    is_test: bool

    @property
    def key(self) -> tuple[str, str | None, str, int]:
        """What names the chunk apart from its text: where it is in the code."""
        return (self.path, self.qualname, self.kind, self.part)


def entry_of(chunk: Chunk, embedding_text: str) -> Entry:
    """The row the manifest holds for a chunk, given the text it is (to be) embedded from."""
    return Entry(
        chunk_id=chunk.id,
        point_id=point_id(chunk.id),
        path=chunk.path,
        qualname=chunk.qualname,
        kind=chunk.kind.value,
        part=chunk.part,
        content_hash=text_hash(chunk.text),
        embed_hash=embed_hash_of(embedding_text),
        text_hash=text_hash(embedding_text),
        start_line=chunk.start_line,
        end_line=chunk.end_line,
        is_test=chunk.is_test,
    )


_DDL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE chunks (
    chunk_id     TEXT PRIMARY KEY,
    point_id     TEXT NOT NULL UNIQUE,
    path         TEXT NOT NULL,
    qualname     TEXT,
    kind         TEXT NOT NULL,
    part         INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    embed_hash   TEXT NOT NULL,
    text_hash    TEXT NOT NULL,
    start_line   INTEGER NOT NULL,
    end_line     INTEGER NOT NULL,
    is_test      INTEGER NOT NULL CHECK (is_test IN (0, 1))
);
CREATE INDEX chunks_by_path ON chunks (path);
"""
# Added in S26 to manifests that are there already, so it is made apart from the rest.
_READERS_DDL = """
CREATE TABLE IF NOT EXISTS readers (
    path    TEXT PRIMARY KEY,
    reader  TEXT NOT NULL,
    version TEXT NOT NULL
);
"""
_COLUMNS = (
    "chunk_id, point_id, path, qualname, kind, part, content_hash, embed_hash, text_hash, "
    "start_line, end_line, is_test"
)


class Manifest:
    """The rows of one collection. Use `open`; `":memory:"` gives one that is not kept."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    @classmethod
    def open(
        cls,
        path: Path | str,
        collection: str,
        model: str | None = None,
        dim: int | None = None,
        create: bool = True,
    ) -> "Manifest":
        """Open (and, unless `create` is false, make) the manifest of a collection.

        A file made for another collection, another model or another vector size is refused
        (`ManifestError`); `model` and `dim` None skip those checks (reading only).
        """
        in_memory = str(path) == ":memory:"
        if not in_memory:
            file = Path(path)
            if not file.is_file() and not create:
                raise FileNotFoundError(file)
            file.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(path))
        manifest = cls(connection)
        try:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'meta'"
            ).fetchone()
            if exists is None:
                connection.executescript(_DDL)
                manifest._write_meta(
                    schema_version=str(SCHEMA_VERSION),
                    collection=collection,
                    model=model or "",
                    dim=str(dim or 0),
                )
                connection.commit()
            else:
                manifest._check(collection, model, dim)
        except Exception:
            connection.close()
            raise
        return manifest

    def _check(self, collection: str, model: str | None, dim: int | None) -> None:
        found = self._meta()
        if found.get("schema_version") != str(SCHEMA_VERSION):
            raise ManifestError(
                f"the manifest has schema version {found.get('schema_version')!r}, expected "
                f"{SCHEMA_VERSION}; delete it and run `rag index` again"
            )
        if found.get("collection") != collection:
            raise ManifestError(
                f"the manifest belongs to collection {found.get('collection')!r}, not "
                f"{collection!r}"
            )
        if model is not None and found.get("model") not in ("", model):
            raise ManifestError(
                f"the manifest was made with {found.get('model')!r}, the embedder is {model!r}; "
                "index again with --recreate"
            )
        if dim is not None and found.get("dim") not in ("0", str(dim)):
            raise ManifestError(
                f"the manifest was made for vectors of {found.get('dim')} numbers, the embedder "
                f"gives {dim}; index again with --recreate"
            )
        if model is not None and found.get("model") == "":
            self._write_meta(model=model, dim=str(dim or 0))
            self._db.commit()

    def close(self) -> None:
        self._db.close()

    # --- meta ------------------------------------------------------------------------------

    def _meta(self) -> dict[str, str]:
        return dict(self._db.execute("SELECT key, value FROM meta"))

    def _write_meta(self, **values: str) -> None:
        self._db.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            list(values.items()),
        )

    def get_meta(self, key: str) -> str | None:
        return self._meta().get(key)

    def set_meta(self, **values: str) -> None:
        self._write_meta(**values)
        self._db.commit()

    # --- rows ------------------------------------------------------------------------------

    def count(self) -> int:
        return int(self._db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])

    def entries(self) -> dict[str, Entry]:
        """Every row, by chunk id."""
        rows = self._db.execute(f"SELECT {_COLUMNS} FROM chunks")
        return {row[0]: _entry_of_row(row) for row in rows}

    def paths(self) -> set[str]:
        return {row[0] for row in self._db.execute("SELECT DISTINCT path FROM chunks")}

    def put(self, entries: Iterable[Entry]) -> None:
        """Add rows, or replace those with the same chunk id or the same point."""
        rows = [
            (
                e.chunk_id,
                e.point_id,
                e.path,
                e.qualname,
                e.kind,
                e.part,
                e.content_hash,
                e.embed_hash,
                e.text_hash,
                e.start_line,
                e.end_line,
                int(e.is_test),
            )
            for e in entries
        ]
        self._db.executemany(
            f"INSERT OR REPLACE INTO chunks ({_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows
        )
        self._db.commit()

    def remove(self, chunk_ids: Sequence[str]) -> None:
        self._db.executemany("DELETE FROM chunks WHERE chunk_id = ?", [(c,) for c in chunk_ids])
        self._db.commit()

    def readers(self) -> dict[str, Reader]:
        """What read each file; empty for a manifest from before that was kept."""
        if not self._db.execute("SELECT 1 FROM sqlite_master WHERE name = 'readers'").fetchone():
            return {}
        rows = self._db.execute("SELECT path, reader, version FROM readers")
        return {path: Reader(name, version) for path, name, version in rows}

    def set_readers(self, readers: Mapping[str, Reader]) -> None:
        """Replace what is kept about the files; written when their chunks are stored."""
        self._db.executescript(_READERS_DDL)
        self._db.execute("DELETE FROM readers")
        self._db.executemany(
            "INSERT INTO readers (path, reader, version) VALUES (?, ?, ?)",
            [(path, reader.name, reader.version) for path, reader in readers.items()],
        )
        self._db.commit()

    def clear(self) -> None:
        self._db.execute("DELETE FROM chunks")
        self._db.commit()


def _entry_of_row(row: tuple) -> Entry:
    return Entry(
        chunk_id=row[0],
        point_id=row[1],
        path=row[2],
        qualname=row[3],
        kind=row[4],
        part=row[5],
        content_hash=row[6],
        embed_hash=row[7],
        text_hash=row[8],
        start_line=row[9],
        end_line=row[10],
        is_test=bool(row[11]),
    )
