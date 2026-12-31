"""The SQLite schema of the symbol graph (decisions D2, D3, D6).

Tables: files, symbols, imports, calls, inherits, depends, plus routes (what an endpoint is),
readers (what read each file, in which version) and meta. The database is built from scratch each
time; there is no migration. Version 2 (S26) added `readers` and the kinds interface, struct and
enum; version 3 (S28) what an adapter of a front end finds; version 4 (S29) endpoints, bindings and
data access as the adapter contract has them, and the candidates of a call; version 5 (S30) which
endpoint answers a call to an API. An older graph can still be read, it only has less in it. Any
other is refused.

How a name was resolved is one of RESOLUTIONS (`coderag.adapters.records`): a definition of the
repository, a builtin, the standard library, another library, or why there is no target.
"""

import sqlite3
from pathlib import Path

from coderag.adapters.records import RESOLUTIONS
from coderag.linking import Status

SCHEMA_VERSION = 5
READABLE = frozenset({"1", "2", "3", "4", "5"})

# alias: SessionDep = Annotated[Session, Depends(get_session)], a module-level name that
# stands for dependencies. conditional: a definition inside an if or a try.
SYMBOL_KINDS = (
    "module",
    "function",
    "method",
    "class",
    "interface",
    "struct",
    "enum",
    "alias",
    "conditional",
)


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

CREATE TABLE readers (
    file_id INTEGER PRIMARY KEY REFERENCES files (id),
    reader  TEXT NOT NULL,
    version TEXT NOT NULL
);

-- What the names were resolved with besides the code (package.json, tsconfig.json).
CREATE TABLE config_files (
    path   TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL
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

-- Since version 3. All of these are empty for a repository without a front end that has an adapter.

-- The chunk a symbol stands in that has none of its own (a function of an object).
CREATE TABLE held_in (
    symbol_id INTEGER PRIMARY KEY REFERENCES symbols (id),
    chunk_id  TEXT NOT NULL
);

-- What the basic reader would say of the calls of a file that an adapter reads: `named_files` are
-- those files, `name_calls` the edges between them, tied by name alone (CONTEXT_LINKS=names).
CREATE TABLE named_files (
    file_id INTEGER PRIMARY KEY REFERENCES files (id)
);
CREATE TABLE name_calls (
    id         INTEGER PRIMARY KEY,
    caller_id  INTEGER NOT NULL REFERENCES symbols (id),
    callee     TEXT NOT NULL,
    resolution TEXT NOT NULL CHECK (resolution IN ({_in(RESOLUTIONS)})),
    target_id  INTEGER REFERENCES symbols (id),
    external   TEXT,
    UNIQUE (caller_id, callee)
);
CREATE INDEX name_calls_by_target ON name_calls (target_id);

-- The facts of the adapter contract, by their ids; derived_from is a JSON list of ids.
CREATE TABLE api_calls (
    id              TEXT PRIMARY KEY,
    symbol_id       INTEGER NOT NULL REFERENCES symbols (id),
    framework       TEXT NOT NULL,
    client          TEXT NOT NULL,
    method          TEXT,
    path            TEXT,
    template        TEXT,
    host            TEXT,
    prefix_complete INTEGER CHECK (prefix_complete IN (0, 1)),
    open            TEXT,
    base            TEXT,
    base_id         INTEGER REFERENCES symbols (id),
    confidence      TEXT NOT NULL,
    start_line      INTEGER NOT NULL,
    end_line        INTEGER NOT NULL,
    final           INTEGER NOT NULL CHECK (final IN (0, 1)),
    derived_from    TEXT NOT NULL
);
CREATE INDEX api_calls_by_symbol ON api_calls (symbol_id);
CREATE INDEX api_calls_by_template ON api_calls (template);

CREATE TABLE mounts (
    id           TEXT PRIMARY KEY,
    symbol_id    INTEGER NOT NULL REFERENCES symbols (id),
    framework    TEXT NOT NULL,
    prefix       TEXT NOT NULL,
    target       TEXT NOT NULL,
    target_id    INTEGER REFERENCES symbols (id),
    start_line   INTEGER NOT NULL,
    derived_from TEXT NOT NULL
);

CREATE TABLE ui_units (
    id        TEXT PRIMARY KEY,
    symbol_id INTEGER NOT NULL REFERENCES symbols (id),
    framework TEXT NOT NULL,
    name      TEXT NOT NULL,
    role      TEXT NOT NULL CHECK (role IN ('component', 'hook'))
);
CREATE INDEX ui_units_by_symbol ON ui_units (symbol_id);

CREATE TABLE ui_routes (
    id           TEXT PRIMARY KEY,
    symbol_id    INTEGER NOT NULL REFERENCES symbols (id),
    framework    TEXT NOT NULL,
    path         TEXT NOT NULL,
    template     TEXT NOT NULL,
    component    TEXT,
    component_id INTEGER REFERENCES symbols (id),
    start_line   INTEGER NOT NULL,
    derived_from TEXT NOT NULL
);

-- Since version 4. Empty for a repository whose endpoints and bindings are all FastAPI's: those are
-- in `routes` and `depends`.

-- Other definitions a call can mean, in the order of the adapter, and how they were found.
CREATE TABLE call_candidates (
    call_id   INTEGER NOT NULL REFERENCES calls (id),
    position  INTEGER NOT NULL,
    target_id INTEGER NOT NULL REFERENCES symbols (id),
    through   TEXT NOT NULL,
    PRIMARY KEY (call_id, position)
);
CREATE INDEX call_candidates_by_target ON call_candidates (target_id);

CREATE TABLE endpoints (
    id              TEXT PRIMARY KEY,
    symbol_id       INTEGER NOT NULL REFERENCES symbols (id),
    framework       TEXT NOT NULL,
    method          TEXT NOT NULL,
    path            TEXT NOT NULL,
    template        TEXT NOT NULL,
    candidates      TEXT NOT NULL, -- a JSON list of templates of which only one is real
    prefix_complete INTEGER NOT NULL CHECK (prefix_complete IN (0, 1)),
    open            TEXT,
    handler         TEXT NOT NULL,
    handler_id      INTEGER REFERENCES symbols (id),
    owner           TEXT,          -- the controller or the group
    owner_id        INTEGER REFERENCES symbols (id),
    confidence      TEXT NOT NULL,
    start_line      INTEGER NOT NULL,
    end_line        INTEGER NOT NULL,
    derived_from    TEXT NOT NULL
);
CREATE INDEX endpoints_by_symbol ON endpoints (symbol_id);
CREATE INDEX endpoints_by_template ON endpoints (template);

CREATE TABLE bindings (
    id           TEXT PRIMARY KEY,
    symbol_id    INTEGER NOT NULL REFERENCES symbols (id),
    framework    TEXT NOT NULL,
    mechanism    TEXT NOT NULL,
    role         TEXT NOT NULL,
    key          TEXT,
    key_id       INTEGER REFERENCES symbols (id),
    provider     TEXT,
    provider_id  INTEGER REFERENCES symbols (id),
    lifetime     TEXT,
    via          TEXT,
    open         TEXT,
    confidence   TEXT NOT NULL,
    start_line   INTEGER NOT NULL,
    end_line     INTEGER NOT NULL,
    derived_from TEXT NOT NULL
);
CREATE INDEX bindings_by_key ON bindings (key_id);

CREATE TABLE data_access (
    id           TEXT PRIMARY KEY,
    symbol_id    INTEGER NOT NULL REFERENCES symbols (id),
    framework    TEXT NOT NULL,
    operation    TEXT NOT NULL,
    entity       TEXT,
    entity_id    INTEGER REFERENCES symbols (id),
    collection   TEXT,
    store        TEXT,
    store_id     INTEGER REFERENCES symbols (id),
    via          TEXT,
    open         TEXT,
    confidence   TEXT NOT NULL,
    start_line   INTEGER NOT NULL,
    end_line     INTEGER NOT NULL,
    derived_from TEXT NOT NULL
);
CREATE INDEX data_access_by_symbol ON data_access (symbol_id);
CREATE INDEX data_access_by_entity ON data_access (entity_id);

-- The definitions a binding or a use of data can mean besides the one it names.
CREATE TABLE fact_candidates (
    fact_id   TEXT NOT NULL,
    position  INTEGER NOT NULL,
    target_id INTEGER NOT NULL REFERENCES symbols (id),
    PRIMARY KEY (fact_id, position)
);

-- Since version 5. Empty for a repository that calls no API.

-- What else a call can ask for, in the order of the adapter.
CREATE TABLE api_call_candidates (
    call_id         TEXT NOT NULL REFERENCES api_calls (id),
    position        INTEGER NOT NULL,
    method          TEXT,
    path            TEXT NOT NULL,
    template        TEXT NOT NULL,
    host            TEXT,
    prefix_complete INTEGER CHECK (prefix_complete IN (0, 1)),
    PRIMARY KEY (call_id, position)
);

-- What sends requests on, between the browser and the server.
CREATE TABLE proxies (
    id           TEXT PRIMARY KEY,
    symbol_id    INTEGER NOT NULL REFERENCES symbols (id),
    framework    TEXT NOT NULL,
    prefix       TEXT NOT NULL,
    target       TEXT,          -- what it puts in the place of the prefix
    host         TEXT,
    open         TEXT,
    confidence   TEXT NOT NULL,
    start_line   INTEGER NOT NULL,
    end_line     INTEGER NOT NULL,
    derived_from TEXT NOT NULL
);

-- What is known of the other end of every final call (`coderag.linking`).
CREATE TABLE api_links (
    call_id TEXT PRIMARY KEY REFERENCES api_calls (id),
    status  TEXT NOT NULL CHECK (status IN ({_in(tuple(Status))})),
    reason  TEXT, -- why nothing answers
    through TEXT  -- what brought the two paths together
);

-- What answers a matched call, or may answer an ambiguous one.
CREATE TABLE api_link_endpoints (
    call_id     TEXT NOT NULL REFERENCES api_links (call_id),
    position    INTEGER NOT NULL,
    endpoint_id TEXT NOT NULL REFERENCES endpoints (id),
    PRIMARY KEY (call_id, position)
);
CREATE INDEX api_link_endpoints_by_endpoint ON api_link_endpoints (endpoint_id);
"""


class SchemaVersionError(Exception):
    """The database file is not a symbol graph of this schema version."""


def create(db_path: Path | None, *, source: str = "") -> sqlite3.Connection:
    """A new, empty graph at db_path, replacing any file that is there; None: only in memory.

    source describes what the graph is built from (for example the commit); it is kept in meta.
    """
    if db_path is not None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_path.unlink(missing_ok=True)
    connection = sqlite3.connect(db_path if db_path is not None else ":memory:")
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
    if row is None or row[0] not in READABLE:
        connection.close()
        found = "none" if row is None else row[0]
        raise SchemaVersionError(
            f"{db_path} has schema version {found}, expected {SCHEMA_VERSION}; rebuild it"
        )
    return connection


def has_table(connection: sqlite3.Connection, name: str) -> bool:
    """Whether the graph is of a version that has the table."""
    query = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
    return connection.execute(query, (name,)).fetchone() is not None
