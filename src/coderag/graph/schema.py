"""The SQLite schema of the symbol graph (decisions D2, D3, D6).

Tables: files, symbols, imports, calls, inherits, depends, plus routes (what an endpoint is)
and meta. The database is built from scratch each time; there is no migration, a database of
another schema version is refused.

How a name was resolved is one of RESOLUTIONS. The first four are targets that are known:
a definition of the repository, a builtin, the standard library, another library. The others
say why a name could not be tied to a target.
"""

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

RESOLVED = ("symbol", "builtin", "stdlib", "external")
UNRESOLVED = (
    "instance",  # response.json(): depends on what the variable is
    "local",  # callback(x), or a nested function: a name of the enclosing function
    "variable",  # handler(x): a module variable
    "chained",  # a.b().c()
    "other",  # x[0](), "text".join(x)
    "unknown",  # a name that is nowhere in sight
    "self",  # self.x or cls.x that the class and its bases do not define
    "super",  # super().x that the bases do not define
    "import",  # tied to the repository (an import of its modules, a member of its classes) but
    # not defined there
    "expression",  # a dependency target that is no name, such as partial(f, 1)
    "none",  # nothing to resolve: a bare Depends() without an annotation
)
RESOLUTIONS = RESOLVED + UNRESOLVED
# alias: SessionDep = Annotated[Session, Depends(get_session)], a module-level name that
# stands for dependencies. conditional: a definition inside an if or a try.
SYMBOL_KINDS = ("module", "function", "method", "class", "alias", "conditional")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


_DDL = f"""
CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE files (
    id         INTEGER PRIMARY KEY,
    path       TEXT NOT NULL UNIQUE,
    module     TEXT NOT NULL,
    is_test    INTEGER NOT NULL CHECK (is_test IN (0, 1)),
    size_bytes INTEGER NOT NULL,
    line_count INTEGER NOT NULL,
    sha256     TEXT NOT NULL,
    has_error  INTEGER NOT NULL CHECK (has_error IN (0, 1))
);

CREATE TABLE symbols (
    id         INTEGER PRIMARY KEY,
    file_id    INTEGER NOT NULL REFERENCES files (id),
    qualname   TEXT NOT NULL,
    name       TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ({_in(SYMBOL_KINDS)})),
    start_line INTEGER NOT NULL,
    end_line   INTEGER NOT NULL,
    signature  TEXT,
    docstring  TEXT,
    decorators TEXT NOT NULL DEFAULT '[]',
    chunk_id   TEXT
);
CREATE INDEX symbols_by_name ON symbols (name);
CREATE INDEX symbols_by_file ON symbols (file_id, qualname);

CREATE TABLE imports (
    id             INTEGER PRIMARY KEY,
    file_id        INTEGER NOT NULL REFERENCES files (id),
    scope          TEXT,
    name           TEXT NOT NULL,
    module         TEXT NOT NULL,
    imported       TEXT,
    level          INTEGER NOT NULL DEFAULT 0,
    target_file_id INTEGER REFERENCES files (id),
    line           INTEGER NOT NULL
);
CREATE INDEX imports_by_file ON imports (file_id, name);

CREATE TABLE calls (
    id         INTEGER PRIMARY KEY,
    caller_id  INTEGER NOT NULL REFERENCES symbols (id),
    callee     TEXT NOT NULL,
    resolution TEXT NOT NULL CHECK (resolution IN ({_in(RESOLUTIONS)})),
    target_id  INTEGER REFERENCES symbols (id),
    external   TEXT,
    UNIQUE (caller_id, callee)
);
CREATE INDEX calls_by_target ON calls (target_id);

CREATE TABLE inherits (
    id         INTEGER PRIMARY KEY,
    class_id   INTEGER NOT NULL REFERENCES symbols (id),
    position   INTEGER NOT NULL,
    base       TEXT NOT NULL,
    resolution TEXT NOT NULL CHECK (resolution IN ({_in(RESOLUTIONS)})),
    target_id  INTEGER REFERENCES symbols (id),
    external   TEXT,
    UNIQUE (class_id, position)
);
CREATE INDEX inherits_by_target ON inherits (target_id);

CREATE TABLE routes (
    id        INTEGER PRIMARY KEY,
    symbol_id INTEGER NOT NULL REFERENCES symbols (id),
    method    TEXT NOT NULL,
    path      TEXT NOT NULL,
    handler   TEXT NOT NULL,
    receiver  TEXT NOT NULL,
    line      INTEGER NOT NULL,
    own       INTEGER NOT NULL CHECK (own IN (0, 1)),
    UNIQUE (symbol_id, line, method, path)
);

CREATE TABLE depends (
    id         INTEGER PRIMARY KEY,
    owner_id   INTEGER NOT NULL REFERENCES symbols (id),
    kind       TEXT NOT NULL CHECK (kind IN ('Depends', 'Security')),
    via        TEXT NOT NULL CHECK (via IN ('default', 'annotated', 'dependencies', 'alias')),
    target     TEXT,
    line       INTEGER NOT NULL,
    resolution TEXT NOT NULL CHECK (resolution IN ({_in(RESOLUTIONS)})),
    target_id  INTEGER REFERENCES symbols (id),
    external   TEXT
);
CREATE INDEX depends_by_owner ON depends (owner_id);
CREATE INDEX depends_by_target ON depends (target_id);
"""


class SchemaVersionError(Exception):
    """The database file is not a symbol graph of this schema version."""


def create(db_path: Path, *, source: str = "") -> sqlite3.Connection:
    """A new, empty graph at db_path, replacing any file that is there.

    source describes what the graph is built from (for example the commit); it is kept in meta.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(_DDL)
    connection.executemany(
        "INSERT INTO meta (key, value) VALUES (?, ?)",
        [("schema_version", str(SCHEMA_VERSION)), ("source", source)],
    )
    connection.commit()
    return connection


def open_graph(db_path: Path) -> sqlite3.Connection:
    """An existing graph, for reading. Raises FileNotFoundError or SchemaVersionError."""
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    connection = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        row = connection.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except sqlite3.DatabaseError as error:
        connection.close()
        raise SchemaVersionError(f"{db_path} is not a symbol graph") from error
    if row is None or row[0] != str(SCHEMA_VERSION):
        connection.close()
        found = "none" if row is None else row[0]
        raise SchemaVersionError(
            f"{db_path} has schema version {found}, expected {SCHEMA_VERSION}; rebuild it"
        )
    return connection
