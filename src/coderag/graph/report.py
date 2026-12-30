"""Measuring the symbol graph of a repository and writing reports/graph.md (decision D14).

Everything outside the timings block comes from the contents of the graph database, which
come from the repository and the code alone, so the report can be regenerated and compared.
"""

import platform
import sqlite3
import statistics
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from coderag.adapters.python.modules import is_stdlib
from coderag.adapters.records import RESOLVED, UNRESOLVED
from coderag.coverage import Scope
from coderag.eval.markdown import TIMINGS_END, TIMINGS_START
from coderag.eval.markdown import number as _n
from coderag.eval.markdown import percent as _pct
from coderag.eval.markdown import table as _table
from coderag.graph.build import build_graph, read_repository

_TABLES = ("files", "symbols", "imports", "calls", "inherits", "routes", "depends")
_TOP = 8
_LABEL = (
    "(SELECT f.path || '::' || s.qualname FROM symbols s JOIN files f ON f.id = s.file_id"
    " WHERE s.id = {column})"
)


@dataclass(frozen=True, slots=True)
class GraphStats:
    source: str
    schema_version: str
    rows: dict[str, int]
    symbol_kinds: dict[str, tuple[int, int]]  # kind -> (source, test)
    imports: dict[str, int]  # where the import leads -> rows
    calls: dict[str, tuple[int, int]]  # resolution -> (source, test), by the caller's file
    top_unresolved: tuple[tuple[str, str, int], ...]  # (callee, resolution, callers)
    inherits: dict[str, int]  # resolution -> rows
    classes: int
    classes_with_bases: int
    inheritance_depths: dict[int, int]  # repository ancestors in a row -> classes
    deepest_class: str
    top_bases: tuple[tuple[str, int], ...]
    routes: int
    endpoints: int
    nested_routes: int
    endpoints_with_dependencies: int
    endpoint_dependency_via: dict[str, int]
    endpoint_dependency_resolution: dict[str, int]
    other_dependencies: int  # dependency rows whose owner is not an endpoint
    dependency_depths: dict[int, int]  # levels of resolved dependencies -> endpoints
    most_reachable: int
    shared_dependencies: tuple[tuple[str, int], ...]
    names_in_several_files: int
    definition_names: int
    top_shared_names: tuple[tuple[str, int], ...]
    alias_symbols: int
    colliding_aliases: tuple[str, ...]
    alias_uses_in_other_files: int

    @property
    def call_total(self) -> int:
        return sum(a + b for a, b in self.calls.values())

    @property
    def calls_known(self) -> int:
        """Calls tied to a target: a symbol of the repository, a builtin or another library."""
        return sum(sum(self.calls.get(name, (0, 0))) for name in RESOLVED)


@dataclass(frozen=True, slots=True)
class BuildTimings:
    read: float  # scan + chunking
    build: float  # the graph from the chunks
    runs: int
    python: str
    system: str
    generated: str


def _scalar(connection: sqlite3.Connection, sql: str, args: tuple = ()) -> int:
    return int(connection.execute(sql, args).fetchone()[0])


def _inheritance_depths(
    connection: sqlite3.Connection,
) -> tuple[dict[int, int], str]:
    """For each class, how many repository classes stand above it in the longest chain."""
    ancestors: dict[int, list[int]] = defaultdict(list)
    for class_id, target_id in connection.execute(
        "SELECT class_id, target_id FROM inherits WHERE target_id IS NOT NULL ORDER BY id"
    ):
        ancestors[class_id].append(target_id)
    memo: dict[int, int] = {}

    def depth(class_id: int, path: frozenset[int]) -> int:
        if class_id in memo:
            return memo[class_id]
        below = [depth(b, path | {class_id}) for b in ancestors[class_id] if b not in path]
        memo[class_id] = 1 + max(below) if below else 0
        return memo[class_id]

    classes = [
        (row[0], row[1])
        for row in connection.execute(
            "SELECT s.id, f.path || '::' || s.qualname FROM symbols s JOIN files f"
            " ON f.id = s.file_id WHERE s.kind = 'class' ORDER BY f.path, s.start_line"
        )
    ]
    depths = Counter(depth(class_id, frozenset()) for class_id, _ in classes)
    deepest = max(classes, key=lambda item: (memo[item[0]], item[1]), default=(0, ""))
    return dict(sorted(depths.items())), deepest[1] if depths else ""


def _dependency_levels(
    connection: sqlite3.Connection, endpoints: set[int]
) -> tuple[dict[int, int], int]:
    """How deep the resolved dependencies of each endpoint go (a dependency that has resolved
    dependencies of its own adds a level), and the most dependencies one endpoint reaches."""
    below: dict[int, list[int]] = defaultdict(list)
    for owner_id, target_id in connection.execute(
        "SELECT owner_id, target_id FROM depends WHERE target_id IS NOT NULL ORDER BY id"
    ):
        below[owner_id].append(target_id)
    memo: dict[int, int] = {}

    def levels(symbol_id: int, path: frozenset[int]) -> int:
        if symbol_id in memo:
            return memo[symbol_id]
        deeper = [levels(t, path | {symbol_id}) for t in below[symbol_id] if t not in path]
        memo[symbol_id] = 1 + max(deeper) if deeper else 0
        return memo[symbol_id]

    def reachable(symbol_id: int) -> set[int]:
        seen: set[int] = set()
        stack = list(below[symbol_id])
        while stack:
            found = stack.pop()
            if found not in seen:
                seen.add(found)
                stack.extend(below[found])
        return seen - {symbol_id}

    counts = Counter(levels(e, frozenset()) for e in sorted(endpoints))
    most = max((len(reachable(e)) for e in endpoints), default=0)
    return dict(sorted(counts.items())), most


def measure_graph(connection: sqlite3.Connection) -> GraphStats:
    """The numbers of a graph database."""
    meta = dict(connection.execute("SELECT key, value FROM meta").fetchall())
    rows = {table: _scalar(connection, f"SELECT COUNT(*) FROM {table}") for table in _TABLES}

    kinds: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for kind, is_test, count in connection.execute(
        "SELECT s.kind, f.is_test, COUNT(*) FROM symbols s JOIN files f ON f.id = s.file_id"
        " GROUP BY s.kind, f.is_test"
    ):
        kinds[kind][is_test] += count

    imports: Counter[str] = Counter()
    for module, target in connection.execute("SELECT module, target_file_id FROM imports"):
        if target is not None:
            imports["a file of the repository"] += 1
        elif module.startswith("."):
            imports["climbs out of the repository"] += 1
        elif is_stdlib(module):
            imports["the standard library"] += 1
        else:
            imports["another library"] += 1

    calls: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for resolution, is_test, count in connection.execute(
        "SELECT c.resolution, f.is_test, COUNT(*) FROM calls c"
        " JOIN symbols s ON s.id = c.caller_id JOIN files f ON f.id = s.file_id"
        " GROUP BY c.resolution, f.is_test"
    ):
        calls[resolution][is_test] += count
    top_unresolved = tuple(
        connection.execute(
            "SELECT callee, resolution, COUNT(*) FROM calls WHERE target_id IS NULL"
            " AND resolution NOT IN ('builtin', 'stdlib', 'external')"
            f" GROUP BY callee, resolution ORDER BY COUNT(*) DESC, callee LIMIT {_TOP}"
        ).fetchall()
    )

    target_label = _LABEL.format(column="i.target_id")
    depths, deepest = _inheritance_depths(connection)
    endpoints = {
        row[0] for row in connection.execute("SELECT DISTINCT symbol_id FROM routes WHERE own = 1")
    }
    placeholders = ",".join("?" for _ in endpoints) or "NULL"
    endpoint_rows = connection.execute(
        f"SELECT via, resolution, owner_id FROM depends WHERE owner_id IN ({placeholders})",
        tuple(sorted(endpoints)),
    ).fetchall()
    levels, most_reachable = _dependency_levels(connection, endpoints)
    shared = connection.execute(
        "SELECT (SELECT f.path || '::' || s.qualname FROM symbols s JOIN files f"
        " ON f.id = s.file_id WHERE s.id = d.target_id), COUNT(DISTINCT d.owner_id) AS users"
        f" FROM depends d WHERE d.target_id IS NOT NULL AND d.owner_id IN ({placeholders})"
        f" GROUP BY d.target_id ORDER BY users DESC, 1 LIMIT {_TOP}",
        tuple(sorted(endpoints)),
    ).fetchall()

    names = (
        "SELECT name, COUNT(DISTINCT file_id) AS files FROM symbols"
        " WHERE kind IN ('function', 'method', 'class', 'alias', 'conditional')"
        " GROUP BY name"
    )
    return GraphStats(
        source=meta.get("source", ""),
        schema_version=meta.get("schema_version", ""),
        rows=rows,
        symbol_kinds={kind: (counts[0], counts[1]) for kind, counts in sorted(kinds.items())},
        imports=dict(imports),
        calls={name: (counts[0], counts[1]) for name, counts in calls.items()},
        top_unresolved=top_unresolved,
        inherits=dict(
            connection.execute("SELECT resolution, COUNT(*) FROM inherits GROUP BY resolution")
        ),
        classes=_scalar(connection, "SELECT COUNT(*) FROM symbols WHERE kind = 'class'"),
        classes_with_bases=_scalar(connection, "SELECT COUNT(DISTINCT class_id) FROM inherits"),
        inheritance_depths=depths,
        deepest_class=deepest,
        top_bases=tuple(
            connection.execute(
                f"SELECT COALESCE(i.external, {target_label}, i.base), COUNT(*) AS n"
                " FROM inherits i"
                f" GROUP BY 1 ORDER BY n DESC, 1 LIMIT {_TOP}"
            ).fetchall()
        ),
        routes=rows["routes"],
        endpoints=len(endpoints),
        nested_routes=_scalar(connection, "SELECT COUNT(*) FROM routes WHERE own = 0"),
        endpoints_with_dependencies=len({owner for _, _, owner in endpoint_rows}),
        endpoint_dependency_via=dict(Counter(via for via, _, _ in endpoint_rows)),
        endpoint_dependency_resolution=dict(Counter(res for _, res, _ in endpoint_rows)),
        other_dependencies=rows["depends"] - len(endpoint_rows),
        dependency_depths=levels,
        most_reachable=most_reachable,
        shared_dependencies=tuple(shared),
        names_in_several_files=_scalar(
            connection, f"SELECT COUNT(*) FROM ({names} HAVING files > 1)"
        ),
        definition_names=_scalar(connection, f"SELECT COUNT(*) FROM ({names})"),
        top_shared_names=tuple(
            connection.execute(
                f"{names} HAVING files > 1 ORDER BY files DESC, name LIMIT {_TOP}"
            ).fetchall()
        ),
        alias_symbols=_scalar(connection, "SELECT COUNT(*) FROM symbols WHERE kind = 'alias'"),
        colliding_aliases=tuple(
            name
            for (name,) in connection.execute(
                "SELECT name FROM symbols WHERE kind = 'alias' GROUP BY name"
                " HAVING COUNT(DISTINCT file_id) > 1 ORDER BY name"
            )
        ),
        alias_uses_in_other_files=_scalar(
            connection,
            "SELECT COUNT(*) FROM depends d JOIN symbols o ON o.id = d.owner_id"
            " JOIN symbols t ON t.id = d.target_id"
            " WHERE d.via = 'alias' AND o.file_id != t.file_id",
        ),
    )


def measure_build(
    root: Path, db_path: Path, sizes: tuple[int, int, Scope], runs: int = 3
) -> BuildTimings:
    """Median times of reading (scan and chunking) and of building the graph from the chunks."""
    reads, builds = [], []
    for _ in range(runs):
        started = time.perf_counter()
        files = read_repository(root, *sizes)
        reads.append(time.perf_counter() - started)
        with tempfile.TemporaryDirectory() as folder:
            started = time.perf_counter()
            build_graph(files, Path(folder) / "timing.sqlite")
            builds.append(time.perf_counter() - started)
    return BuildTimings(
        read=statistics.median(reads),
        build=statistics.median(builds),
        runs=runs,
        python=platform.python_version(),
        system=f"{platform.system()} {platform.machine()}",
        generated=date.today().isoformat(),
    )


# --- rendering -----------------------------------------------------------------------------------


def _timings_block(timings: BuildTimings | None, stats: GraphStats) -> str:
    if timings is None:
        body = "Not measured in this run."
    else:
        rows = [
            ["scan and chunking", f"{timings.read:.3f} s"],
            ["graph from the chunks", f"{timings.build:.3f} s"],
            ["all", f"{timings.read + timings.build:.3f} s"],
        ]
        body = (
            f"Generated {timings.generated} on {timings.system} with Python {timings.python}; "
            f"median of {timings.runs} runs.\n\n" + _table(["Stage", "Time"], rows)
        )
    return f"{TIMINGS_START}\n## Timings\n\n{body}\n{TIMINGS_END}"


def render_graph_report(stats: GraphStats, timings: BuildTimings | None = None) -> str:
    """The report as markdown."""
    sections = [
        _header(stats),
        _size_section(stats),
        _calls_section(stats),
        _inheritance_section(stats),
        _endpoint_section(stats),
        _collisions_section(stats),
        _limits_section(stats),
        _timings_block(timings, stats),
        _reproduce_section(),
    ]
    return "\n\n".join(sections) + "\n"


def _header(s: GraphStats) -> str:
    unresolved = s.call_total - s.calls_known
    symbol_calls = sum(s.calls.get("symbol", (0, 0)))
    return (
        "# Symbol graph report\n\n"
        "What the SQLite symbol graph (`rag graph-build`) holds for the target repository and how "
        "far names could be tied to definitions. Generated by `rag graph-report`, see "
        "[Reproducing](#reproducing-the-numbers).\n\n"
        f"- Built from: `{s.source}`, schema version {s.schema_version}\n\n"
        "## Summary\n\n"
        f"- {_n(s.rows['symbols'])} symbols in {_n(s.rows['files'])} files, "
        f"{_n(s.rows['imports'])} imports, {_n(s.rows['calls'])} calls, "
        f"{_n(s.rows['inherits'])} inheritance links, {_n(s.rows['routes'])} routes and "
        f"{_n(s.rows['depends'])} dependencies.\n"
        f"- Calls: {_pct(s.calls_known, s.call_total)} are tied to a target "
        f"({_pct(symbol_calls, s.call_total)} to a definition of the repository), "
        f"{_pct(unresolved, s.call_total)} are not.\n"
        f"- Inheritance: {_n(s.classes_with_bases)} of {_n(s.classes)} classes have bases; "
        f"{_n(s.inherits.get('symbol', 0))} of {_n(s.rows['inherits'])} links lead to a class "
        "of the repository.\n"
        f"- Endpoints: {_n(s.endpoints)} functions declare a route of their own, "
        f"{_n(s.endpoints_with_dependencies)} of them with dependencies; "
        f"{_n(s.endpoint_dependency_resolution.get('symbol', 0))} of "
        f"{_n(sum(s.endpoint_dependency_resolution.values()))} of those dependencies lead to a "
        "definition."
    )


def _size_section(s: GraphStats) -> str:
    rows = [[f"`{table}`", _n(count)] for table, count in s.rows.items()]
    kinds = [[f"`{kind}`", _n(a), _n(b), _n(a + b)] for kind, (a, b) in s.symbol_kinds.items()]
    imports = [[where, _n(count)] for where, count in sorted(s.imports.items())]
    return (
        "## Size\n\n" + _table(["Table", "Rows"], rows) + "\n\n### Symbols\n\n"
        "`module` is one per file (the home of module-level code), `alias` a name such as "
        "`SessionDep = Annotated[..., Depends(...)]`, `conditional` a definition inside an "
        "`if` or `try`.\n\n"
        + _table(["Kind", "Source", "Tests", "All"], kinds)
        + "\n\n### Where imports lead\n\n"
        + _table(["Import of", "Rows"], imports)
    )


def _calls_section(s: GraphStats) -> str:
    order = [*RESOLVED, *UNRESOLVED]
    rows = []
    for name in order:
        a, b = s.calls.get(name, (0, 0))
        if a + b:
            group = "tied to a target" if name in RESOLVED else "not tied"
            rows.append([f"`{name}`", group, _n(a), _n(b), _n(a + b), _pct(a + b, s.call_total)])
    unresolved = [
        [f"`{callee}`", f"`{resolution}`", _n(callers)]
        for callee, resolution, callers in s.top_unresolved
    ]
    return (
        "## Calls\n\n"
        "A row is one callee written in one symbol (a callee a symbol uses several times counts "
        "once), so these counts are smaller than the call occurrences of the phase 1 report. "
        "Resolution goes through the file's own definitions and its imports, followed through "
        "re-exports and submodules; `self.x` and `super().x` are looked up in the class and its "
        "bases. The reason a call stays unresolved is the category the call's file gave it "
        "(`instance`: a method of a parameter or a variable, whose type is not known).\n\n"
        + _table(["Resolution", "Meaning", "Source", "Tests", "All", "Share"], rows, left=(0, 1))
        + "\n\nThe callees that stay unresolved most often (callers per callee):\n\n"
        + _table(["Callee", "Reason", "Callers"], unresolved, left=(0, 1))
    )


def _inheritance_section(s: GraphStats) -> str:
    rows = [[f"`{name}`", _n(count)] for name, count in sorted(s.inherits.items())]
    depths = [[str(depth), _n(count)] for depth, count in s.inheritance_depths.items()]
    bases = [[f"`{name}`", _n(count)] for name, count in s.top_bases]
    return (
        "## Inheritance\n\n"
        f"{_n(s.classes_with_bases)} of {_n(s.classes)} classes name at least one base. How each "
        "base was resolved:\n\n"
        + _table(["Resolution", "Links"], rows)
        + "\n\nClasses by the number of repository classes above them in the longest chain "
        f"(the deepest is `{s.deepest_class or 'none'}`):\n\n"
        + _table(["Repository ancestors in a row", "Classes"], depths)
        + "\n\nThe most used bases:\n\n"
        + _table(["Base", "Subclasses"], bases)
    )


def _endpoint_section(s: GraphStats) -> str:
    via = [[f"`{name}`", _n(count)] for name, count in sorted(s.endpoint_dependency_via.items())]
    resolution = [
        [f"`{name}`", _n(count)] for name, count in sorted(s.endpoint_dependency_resolution.items())
    ]
    depths = [[str(depth), _n(count)] for depth, count in s.dependency_depths.items()]
    shared = [[f"`{name}`", _n(count)] for name, count in s.shared_dependencies]
    return (
        "## Endpoints and dependencies\n\n"
        f"{_n(s.routes)} routes are declared. {_n(s.endpoints)} of them belong to a function of "
        f"the same name, an endpoint; {_n(s.nested_routes)} are declared inside other code (inside "
        "a test, mostly): their dependencies stay with the enclosing symbol and are not counted as "
        f"an endpoint's. {_n(s.endpoints_with_dependencies)} of {_n(s.endpoints)} endpoints have "
        "dependencies of their own; the other "
        f"{_n(s.other_dependencies)} dependency rows belong to code that is not an endpoint "
        "(module-level `dependencies=`, aliases, helpers, tests).\n\n"
        "### Dependencies of endpoints, by where they are written\n\n"
        + _table(["Written as", "Rows"], via)
        + "\n\n### And by what they were resolved to\n\n"
        + _table(["Resolution", "Rows"], resolution)
        + "\n\n### Depth\n\n"
        "A dependency that has dependencies of its own (resolved ones) adds a level. Endpoints by "
        "levels (0: none resolved); one endpoint reaches at most "
        f"{_n(s.most_reachable)} dependencies.\n\n"
        + _table(["Levels", "Endpoints"], depths)
        + "\n\n### Used by the most endpoints\n\n"
        + _table(["Dependency", "Endpoints"], shared)
    )


def _collisions_section(s: GraphStats) -> str:
    names = [[f"`{name}`", _n(count)] for name, count in s.top_shared_names]
    aliases = ", ".join(f"`{name}`" for name in s.colliding_aliases) or "none"
    return (
        "## Names that several files define\n\n"
        f"{_n(s.names_in_several_files)} of {_n(s.definition_names)} defined names are defined in "
        "more than one file. A name is therefore never looked up across the repository: it is "
        "tied to a definition only through the file's own definitions and its imports.\n\n"
        + _table(["Name", "Files"], names)
        + f"\n\n{_n(s.alias_symbols)} dependency aliases are defined; the same alias name in "
        f"more than one file: {aliases}. Alias uses whose dependencies are defined in another "
        f"file than the user: {_n(s.alias_uses_in_other_files)}."
    )


def _limits_section(s: GraphStats) -> str:
    return (
        "## Known limits\n\n"
        "- **No types.** A method of a parameter or variable (`response.json()`, `client.get()`) "
        "is not tied to a definition; `rag callers` lists such calls separately, by name only.\n"
        "- **Static reading.** `self.x` is looked up in the class and its bases as written, not in "
        "the runtime class; a method an instance gets in another way is not found.\n"
        "- **Bases and dependencies are names.** A base or a `Depends(...)` target that is an "
        "expression (`make_base()`, `partial(f, 1)`) stays unresolved.\n"
        "- **Declared inside code.** Functions defined inside functions are not symbols; a route "
        "or a dependency declared there belongs to the enclosing symbol.\n"
        "- **Only what the chunks say.** Imports and aliases are read from the file itself; "
        "everything else comes from the chunks (the same limits as the phase 1 report).\n"
        "- **One build, no increments.** The database is built from scratch each time."
    )


def _reproduce_section() -> str:
    return (
        "## Reproducing the numbers\n\n"
        "With the pinned clone in `data/repos/fastapi` (see the README):\n\n"
        "```bash\n"
        "uv run python -m coderag graph-report --output reports/graph.md\n"
        "```\n\n"
        "The command builds the graph, measures it and rewrites this file; `--no-timings` skips "
        "the timing runs. Everything outside the timings block is deterministic, and "
        "`tests/test_graph_report.py` fails when this file no longer matches what the command "
        "would print."
    )
