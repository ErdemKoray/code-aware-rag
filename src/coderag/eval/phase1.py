"""The phase 1 report (M1): what scanning, parsing and chunking do to a repository.

`measure` runs the whole pipeline over a repository and collects the numbers; `render_report`
turns them into markdown (reports/phase1.md). Apart from the block between the timings markers,
which holds times, the date and the environment, the report depends only on the repository and
the code, so it can be regenerated and compared (tests/test_phase1.py does).
"""

import ast
import importlib.metadata
import platform
import statistics
import subprocess
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath

from tree_sitter import Node

from coderag.chunking.calls import CallCategory, FileCalls
from coderag.chunking.chunker import chunk_source
from coderag.chunking.model import Chunk, ChunkKind
from coderag.embed.text import embedding_text
from coderag.eval.ast_check import CheckResult, run_checks
from coderag.parsing.python import parse
from coderag.scan import PRUNED_DIR_NAMES, scan

SMALL_CHUNK_BYTES = 200
TIMINGS_START = "<!-- timings:start -->"
TIMINGS_END = "<!-- timings:end -->"
_REGISTRATION_CALLS = (
    "add_api_route",
    "add_api_websocket_route",
    "add_route",
    "add_websocket_route",
    "mount",
    "include_router",
)


@dataclass(frozen=True, slots=True)
class GitCheck:
    """The indexed files against the files git tracks."""

    tracked: int  # .py files git tracks
    in_pruned_dirs: int  # of those, in directories the scanner prunes (docs_src/, scripts/, ...)
    only_scan: int  # indexed but not left after pruning in git's list
    only_git: int  # the reverse


@dataclass(frozen=True, slots=True)
class Phase1:
    tag: str
    sha: str
    max_file_size_bytes: int
    max_chunk_bytes: int
    versions: dict[str, str]
    # scan
    included: int
    included_tests: int
    included_bytes: int
    excluded: dict[str, int]
    pruned_dirs: tuple[str, ...]
    unreadable_dirs: tuple[str, ...]
    largest: tuple[tuple[str, int], ...]
    git: GitCheck | None
    # parse
    parse_agreement: dict[
        str, int
    ]  # both_valid / only_tree_sitter_error / only_ast_error / both_invalid
    # chunking
    kind_counts: dict[str, tuple[int, int]]  # kind -> (source, test)
    size_stats: dict[str, tuple[int, int, int]]  # kind -> (p50, p90, max) bytes
    split_units: dict[str, tuple[int, int]]  # kind -> (units, parts)
    most_parts: tuple[tuple[str, int], ...]
    small_chunks: dict[str, tuple[int, int, int]]  # kind -> (all, source, test) under 200 bytes
    invariants: dict[str, int]
    # metadata
    fields: dict[str, tuple[int, int]]  # field -> (source chunks, test chunks) that have it
    routes: dict[str, int]  # method -> distinct routes
    route_chunks: int
    dependencies: dict[str, int]  # via -> distinct records
    dependency_kinds: dict[str, int]
    dependency_chunks: int
    calls: dict[str, dict[str, int]]  # group -> category -> calls
    calls_per_chunk: tuple[int, int, int]
    imports_per_chunk: tuple[int, int, int]
    registrations: dict[str, tuple[int, int]]  # call name -> (source, test)
    embedding_over_limit: int
    embedding_overhead: tuple[int, int, int]
    # the comparison with ast
    checks: tuple[CheckResult, ...]

    @property
    def files(self) -> int:
        return self.included

    @property
    def chunks(self) -> int:
        return sum(source + test for source, test in self.kind_counts.values())


@dataclass(frozen=True, slots=True)
class Timings:
    scan: float
    tree_sitter: float
    ast: float
    chunk: float
    runs: int
    python: str
    system: str
    generated: str


# --- measuring ----------------------------------------------------------------------------------


def _percentile(values: Sequence[int], fraction: float) -> int:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))] if ordered else 0


def _stats(values: Sequence[int]) -> tuple[int, int, int]:
    return _percentile(values, 0.5), _percentile(values, 0.9), max(values, default=0)


def _git_check(root: Path, included: set[str]) -> GitCheck | None:
    """Compare with `git ls-files`; None when the directory is not a git clone of its own."""
    if not (root / ".git").exists():
        return None
    try:
        done = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "ls-files", "*.py"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if done.returncode != 0:
        return None
    tracked = {line for line in done.stdout.splitlines() if line}
    pruned = {
        path
        for path in tracked
        if any(p in PRUNED_DIR_NAMES for p in PurePosixPath(path).parts[:-1])
    }
    kept = tracked - pruned
    return GitCheck(len(tracked), len(pruned), len(included - kept), len(kept - included))


def _invariants(
    sources: dict[str, bytes], chunks: dict[str, tuple[Chunk, ...]], limit: int
) -> dict[str, int]:
    uncovered = doubled = text_differs = over_limit = long_single_lines = with_error = 0
    ids: Counter[str] = Counter()
    for path, source in sources.items():
        lines = source.split(b"\n")
        owners: Counter[int] = Counter()
        for chunk in chunks[path]:
            owners.update(range(chunk.start_line, chunk.end_line + 1))
            ids[chunk.id] += 1
            cited = b"\n".join(lines[chunk.start_line - 1 : chunk.end_line])
            text_differs += chunk.text.encode("utf-8") != cited
            with_error += chunk.has_error
            if chunk.size_bytes > limit:
                if chunk.start_line == chunk.end_line:
                    long_single_lines += 1
                else:
                    over_limit += 1
        for number, line in enumerate(lines, start=1):
            doubled += owners[number] > 1
            uncovered += bool(line.strip()) and owners[number] == 0
    return {
        "non-blank lines in no chunk": uncovered,
        "lines in more than one chunk": doubled,
        "chunk text different from the cited lines": text_differs,
        "multi-line chunks over the size limit": over_limit,
        "duplicate chunk ids": sum(count > 1 for count in ids.values()),
        "chunks of files with syntax errors": with_error,
        "single-line chunks over the size limit (kept whole)": long_single_lines,
    }


def _registration_calls(sources: dict[str, bytes], tests: set[str]) -> dict[str, tuple[int, int]]:
    found = {name: [0, 0] for name in _REGISTRATION_CALLS}
    for path, source in sources.items():
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in found:
                    found[node.func.attr][path in tests] += 1
    return {name: (source, test) for name, (source, test) in found.items()}


def measure(
    root: Path, *, max_file_size_bytes: int, max_chunk_bytes: int, tag: str, sha: str
) -> Phase1:
    """Scan, parse and chunk the repository at root and compare the result with `ast`."""
    result = scan(root, max_file_size_bytes)
    tests = {file.path for file in result.included if file.is_test}
    sources = {file.path: (root / file.path).read_bytes() for file in result.included}
    trees: dict[str, Node] = {}
    agreement = Counter()
    for path, source in sources.items():
        parsed = parse(source)
        trees[path] = parsed.tree.root_node
        try:
            ast.parse(source)
            ast_ok = True
        except (SyntaxError, ValueError):
            ast_ok = False
        agreement[(not parsed.has_error, ast_ok)] += 1
    chunks = {path: chunk_source(source, path, max_chunk_bytes) for path, source in sources.items()}
    everything = [(path in tests, chunk) for path, found in chunks.items() for chunk in found]

    kind_counts = {}
    size_stats = {}
    small = {}
    for kind in ChunkKind:
        group = [(is_test, c) for is_test, c in everything if c.kind is kind]
        kind_counts[kind.value] = (
            sum(not is_test for is_test, _ in group),
            sum(is_test for is_test, _ in group),
        )
        size_stats[kind.value] = _stats([c.size_bytes for _, c in group])
        little = [is_test for is_test, c in group if c.size_bytes < SMALL_CHUNK_BYTES]
        small[kind.value] = (len(little), little.count(False), little.count(True))
    split: dict[str, list[int]] = {}
    parts_by_unit: list[tuple[str, int]] = []
    for _, chunk in everything:
        if chunk.part == 1 and chunk.part_count > 1:
            units = split.setdefault(chunk.kind.value, [0, 0])
            units[0] += 1
            units[1] += chunk.part_count
            parts_by_unit.append((f"{chunk.path}::{chunk.qualname}", chunk.part_count))
    parts_by_unit.sort(key=lambda item: (-item[1], item[0]))

    def with_field(test: Callable[[Chunk], bool]) -> tuple[int, int]:
        return (
            sum(test(c) for is_test, c in everything if not is_test),
            sum(test(c) for is_test, c in everything if is_test),
        )

    fields = {
        "signature": with_field(lambda c: c.signature is not None),
        "docstring": with_field(lambda c: c.docstring is not None),
        "decorators": with_field(lambda c: bool(c.decorators)),
        "imports": with_field(lambda c: bool(c.imports)),
        "calls": with_field(lambda c: bool(c.calls)),
        "routes": with_field(lambda c: bool(c.routes)),
        "dependencies": with_field(lambda c: bool(c.dependencies)),
    }
    routes = {
        (c.path, r.line, r.method, r.path, r.handler) for _, c in everything for r in c.routes
    }
    dependencies = {
        (c.path, d.line, d.kind, d.via, d.target) for _, c in everything for d in c.dependencies
    }
    categories: dict[str, Counter[str]] = {"source": Counter(), "test": Counter(), "all": Counter()}
    for path, root_node in trees.items():
        group = "test" if path in tests else "source"
        for call in FileCalls(root_node).calls:
            categories[group][call.category.value] += 1
            categories["all"][call.category.value] += 1
    overheads = []
    over_limit = 0
    for _, chunk in everything:
        size = len(embedding_text(chunk).encode("utf-8"))
        overheads.append(size - chunk.size_bytes)
        over_limit += size > max_chunk_bytes

    return Phase1(
        tag=tag,
        sha=sha,
        max_file_size_bytes=max_file_size_bytes,
        max_chunk_bytes=max_chunk_bytes,
        versions={
            name: importlib.metadata.version(name) for name in ("tree-sitter", "tree-sitter-python")
        },
        included=len(result.included),
        included_tests=result.test_count,
        included_bytes=sum(file.size_bytes for file in result.included),
        excluded={reason.value: count for reason, count in result.exclusion_counts.items()},
        pruned_dirs=result.pruned_dirs,
        unreadable_dirs=result.unreadable_dirs,
        largest=result.largest(5),
        git=_git_check(root, set(sources)),
        parse_agreement={
            "valid for both": agreement[(True, True)],
            "valid only for tree-sitter": agreement[(True, False)],
            "valid only for ast": agreement[(False, True)],
            "invalid for both": agreement[(False, False)],
        },
        kind_counts=kind_counts,
        size_stats=size_stats,
        split_units={kind: (units, parts) for kind, (units, parts) in split.items()},
        most_parts=tuple(parts_by_unit[:3]),
        small_chunks=small,
        invariants=_invariants(sources, chunks, max_chunk_bytes),
        fields=fields,
        routes=dict(Counter(method for _, _, method, _, _ in routes)),
        route_chunks=sum(bool(c.routes) for _, c in everything),
        dependencies=dict(Counter(via.value for _, _, _, via, _ in dependencies)),
        dependency_kinds=dict(Counter(kind.value for _, _, kind, _, _ in dependencies)),
        dependency_chunks=sum(bool(c.dependencies) for _, c in everything),
        calls={group: dict(counter) for group, counter in categories.items()},
        calls_per_chunk=_stats([len(c.calls) for _, c in everything]),
        imports_per_chunk=_stats([len(c.imports) for _, c in everything]),
        registrations=_registration_calls(sources, tests),
        embedding_over_limit=over_limit,
        embedding_overhead=_stats(overheads),
        checks=tuple(run_checks(sources, chunks)),
    )


def measure_timings(
    root: Path, *, max_file_size_bytes: int, max_chunk_bytes: int, runs: int = 3
) -> Timings:
    """Median wall-clock times of the stages, over `runs` runs, files already read."""
    files = [
        (file.path, (root / file.path).read_bytes())
        for file in scan(root, max_file_size_bytes).included
    ]

    def median_of(stage: Callable[[], object]) -> float:
        times = []
        for _ in range(runs):
            started = time.perf_counter()
            stage()
            times.append(time.perf_counter() - started)
        return statistics.median(times)

    return Timings(
        scan=median_of(lambda: scan(root, max_file_size_bytes)),
        tree_sitter=median_of(lambda: [parse(source) for _, source in files]),
        ast=median_of(lambda: [ast.parse(source) for _, source in files]),
        chunk=median_of(lambda: [chunk_source(s, p, max_chunk_bytes) for p, s in files]),
        runs=runs,
        python=platform.python_version(),
        system=f"{platform.system()} {platform.machine()}",
        generated=date.today().isoformat(),
    )


# --- rendering -----------------------------------------------------------------------------------


def _n(value: int) -> str:
    return f"{value:,}"


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "0.0%"


def _table(headers: list[str], rows: list[list[str]], left: tuple[int, ...] = (0,)) -> str:
    """A markdown table; the columns in `left` are left-aligned, the others right-aligned."""
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" if i in left else "---:" for i in range(len(headers))) + "|",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def _timings_block(timings: Timings | None, result: Phase1) -> str:
    if timings is None:
        body = "Not measured in this run."
    else:
        megabytes = result.included_bytes / 1_000_000
        rows = [
            ["scan", f"{timings.scan:.3f} s", ""],
            [
                "parse, tree-sitter",
                f"{timings.tree_sitter:.3f} s",
                f"{megabytes / timings.tree_sitter:.1f} MB/s" if timings.tree_sitter else "",
            ],
            [
                "parse, Python `ast`",
                f"{timings.ast:.3f} s",
                f"{megabytes / timings.ast:.1f} MB/s" if timings.ast else "",
            ],
            [
                "chunking (parse included)",
                f"{timings.chunk:.3f} s",
                f"{result.chunks / timings.chunk:,.0f} chunks/s" if timings.chunk else "",
            ],
        ]
        body = (
            f"Generated {timings.generated} on {timings.system} with Python {timings.python}; "
            f"median of {timings.runs} runs over {_n(result.included)} files already in memory.\n\n"
            + _table(["Stage", "Time", "Rate"], rows)
        )
    return f"{TIMINGS_START}\n## Timings\n\n{body}\n{TIMINGS_END}"


def strip_timings(text: str) -> str:
    """The report without its timings block: the part that does not change from run to run."""
    start = text.find(TIMINGS_START)
    end = text.find(TIMINGS_END)
    if start < 0 or end < 0:
        return text
    return text[:start] + text[end + len(TIMINGS_END) :]


def render_report(result: Phase1, timings: Timings | None = None) -> str:
    """The report as markdown."""
    sections = [
        _header(result),
        _scan_section(result),
        _parse_section(result),
        _chunking_section(result),
        _metadata_section(result),
        _ast_section(result),
        _limits_section(result),
        _timings_block(timings, result),
        _reproduce_section(),
    ]
    return "\n\n".join(sections) + "\n"


def _header(r: Phase1) -> str:
    versions = ", ".join(f"{name} {version}" for name, version in r.versions.items())
    return (
        "# Phase 1 report: scanning, parsing and chunking\n\n"
        "Milestone M1: the structure-aware chunker works on the target repository and is checked "
        "against an independent parser. This report is generated by `rag phase1-report` "
        "(see [Reproducing](#reproducing-the-numbers)); the numbers below are what that command "
        "printed.\n\n"
        f"- Target: FastAPI `{r.tag}`, commit `{r.sha}`\n"
        f"- Settings: max file size {_n(r.max_file_size_bytes)} bytes, max chunk size "
        f"{_n(r.max_chunk_bytes)} bytes\n"
        f"- Parsers: {versions}; Python's `ast` is the independent reference\n\n"
        "## Summary\n\n"
        f"- {_n(r.included)} files are indexed ({_n(r.included_tests)} of them tests), "
        f"{_n(sum(r.excluded.values()))} excluded.\n"
        f"- tree-sitter and `ast` agree on whether the file is valid for "
        f"{_n(r.parse_agreement['valid for both'] + r.parse_agreement['invalid for both'])} of "
        f"{_n(r.included)} files; {_n(r.parse_agreement['valid for both'])} are valid for both.\n"
        f"- {_n(r.chunks)} chunks; every non-blank line is in exactly one chunk "
        f"({_n(r.invariants['non-blank lines in no chunk'])} lines in none, "
        f"{_n(r.invariants['lines in more than one chunk'])} in several).\n"
        f"- {_n(sum(len(c.mismatches) for c in r.checks))} differences from `ast` in "
        f"{_n(sum(c.compared for c in r.checks))} comparisons across {len(r.checks)} checks.\n"
        f"- {_n(r.route_chunks)} chunks declare FastAPI routes and "
        f"{_n(r.dependency_chunks)} declare dependencies; "
        f"{_pct(_unresolved(r.calls['all']), sum(r.calls['all'].values()))} of calls cannot be "
        "resolved by name."
    )


def _unresolved(counts: dict[str, int]) -> int:
    return sum(
        n for name, n in counts.items() if not CallCategory(name).is_resolved and name != "super"
    )


def _scan_section(r: Phase1) -> str:
    reasons = [[name, _n(count)] for name, count in r.excluded.items()]
    largest = [[f"`{path}`", f"{size / 1000:,.1f} KB"] for path, size in r.largest]
    lines = [
        "## Scan\n",
        f"{_n(r.included)} `.py` files are indexed, {_n(r.included_tests)} tagged as tests "
        f"({_pct(r.included_tests, r.included)}), {r.included_bytes / 1_000_000:.2f} MB in all. "
        f"Pruned directories: {', '.join(f'`{d}`' for d in r.pruned_dirs) or 'none'}. "
        f"Directories that could not be listed: {len(r.unreadable_dirs)}.\n",
        _table(["Excluded because", "Files"], reasons),
        "",
        "Largest indexed files:\n",
        _table(["File", "Size"], largest),
    ]
    if r.git is None:
        lines.append("\nThe check against `git ls-files` was not possible (not a git clone).")
    else:
        g = r.git
        lines.append(
            f'\nAgainst `git ls-files "*.py"`: git tracks {_n(g.tracked)} `.py` files, '
            f"{_n(g.in_pruned_dirs)} of them in pruned directories, which leaves "
            f"{_n(g.tracked - g.in_pruned_dirs)}; the scan found {_n(r.included)}. "
            f"Only in the scan: {_n(g.only_scan)}; only in git: {_n(g.only_git)}."
        )
    return "\n".join(lines)


def _parse_section(r: Phase1) -> str:
    rows = [[name, _n(count)] for name, count in r.parse_agreement.items()]
    return (
        "## Parse\n\n"
        "Every indexed file is parsed twice, by tree-sitter (what the chunker uses) and by "
        "Python's own `ast`. A file is valid for tree-sitter when its tree has no `ERROR` or "
        "`MISSING` node.\n\n" + _table(["Outcome", "Files"], rows)
    )


def _chunking_section(r: Phase1) -> str:
    kinds = [
        [f"`{kind}`", _n(s), _n(t), _n(s + t), _pct(s + t, r.chunks)]
        for kind, (s, t) in r.kind_counts.items()
    ]
    source_total = sum(s for s, _ in r.kind_counts.values())
    test_total = sum(t for _, t in r.kind_counts.values())
    kinds.append(["**all**", _n(source_total), _n(test_total), _n(r.chunks), "100.0%"])
    sizes = [
        [f"`{kind}`", _n(p50), _n(p90), _n(biggest)]
        for kind, (p50, p90, biggest) in r.size_stats.items()
    ]
    split = [[f"`{kind}`", _n(units), _n(parts)] for kind, (units, parts) in r.split_units.items()]
    split_units = sum(units for units, _ in r.split_units.values())
    split_parts = sum(parts for _, parts in r.split_units.values())
    small = [
        [f"`{kind}`", _n(total), _n(s), _n(t)] for kind, (total, s, t) in r.small_chunks.items()
    ]
    small_all = [sum(v[i] for v in r.small_chunks.values()) for i in range(3)]
    small.append(["**all**", _n(small_all[0]), _n(small_all[1]), _n(small_all[2])])
    invariants = [[name, _n(count)] for name, count in r.invariants.items()]
    most = ", ".join(f"`{name}` ({parts} parts)" for name, parts in r.most_parts)
    return (
        "## Chunking\n\n"
        f"{_n(r.included)} files become {_n(r.chunks)} chunks "
        f"({_pct(test_total, r.chunks)} from tests). Chunks follow the code: a function, a class "
        "without methods, a class header, each method, and the module code in between.\n\n"
        "### Chunks by kind\n\n"
        + _table(["Kind", "Source", "Tests", "All", "Share"], kinds)
        + "\n\n### Size in bytes\n\n"
        f"The limit is {_n(r.max_chunk_bytes)} bytes of text.\n\n"
        + _table(["Kind", "Median", "90th percentile", "Largest"], sizes)
        + "\n\n### Units split for size\n\n"
        f"{_n(split_units)} units were too big for one chunk and became {_n(split_parts)} parts, "
        "cut between parameters and statements and as evenly as the syntax allows. "
        f"Most parts: {most or 'none'}.\n\n"
        + _table(["Kind", "Units", "Parts"], split)
        + f"\n\n### Chunks under {SMALL_CHUNK_BYTES} bytes\n\n"
        f"{_n(small_all[0])} chunks ({_pct(small_all[0], r.chunks)}) are this small: short test "
        "functions, module code such as a few imports, one-line classes and class headers. They "
        "are kept as they are.\n\n"
        + _table(["Kind", "All", "Source", "Tests"], small)
        + "\n\n### Guarantees\n\n"
        + _table(["Checked over all chunks", "Count"], invariants)
    )


def _metadata_section(r: Phase1) -> str:
    fields = [[f"`{name}`", _n(s), _n(t), _n(s + t)] for name, (s, t) in r.fields.items()]
    calls = []
    for group in ("source", "test", "all"):
        counts = r.calls[group]
        total = sum(counts.values())
        resolved = sum(n for name, n in counts.items() if CallCategory(name).is_resolved)
        supers = counts.get("super", 0)
        calls.append(
            [
                group,
                _n(total),
                f"{_n(resolved)} ({_pct(resolved, total)})",
                _n(supers),
                f"{_n(total - resolved - supers)} ({_pct(total - resolved - supers, total)})",
            ]
        )
    categories = [
        [f"`{c.value}`", _n(r.calls["source"].get(c.value, 0)), _n(r.calls["test"].get(c.value, 0))]
        for c in CallCategory
    ]
    methods = ", ".join(
        f"{m} {_n(n)}" for m, n in sorted(r.routes.items(), key=lambda i: (-i[1], i[0]))
    )
    via = ", ".join(
        f"`{v}` {_n(n)}" for v, n in sorted(r.dependencies.items(), key=lambda i: (-i[1], i[0]))
    )
    kinds = ", ".join(f"`{k}` {_n(n)}" for k, n in sorted(r.dependency_kinds.items()))
    registrations = [[f"`{name}`", _n(s), _n(t)] for name, (s, t) in r.registrations.items()]
    p50, p90, biggest = r.calls_per_chunk
    ip50, ip90, ibiggest = r.imports_per_chunk
    e50, e90, emax = r.embedding_overhead
    return (
        "## Metadata\n\n"
        "Each chunk carries what defines its unit (signature, docstring, decorators), what its own "
        "lines use (imports, calls) and what they declare for FastAPI (routes, dependencies).\n\n"
        "### Coverage\n\n"
        "Chunks that have the field:\n\n"
        + _table(["Field", "Source", "Tests", "All"], fields)
        + "\n\n### FastAPI routes and dependencies\n\n"
        f"- Routes: {_n(sum(r.routes.values()))} distinct, in {_n(r.route_chunks)} chunks "
        f"({methods or 'none'}).\n"
        f"- Dependencies: {_n(sum(r.dependencies.values()))} distinct records in "
        f"{_n(r.dependency_chunks)} chunks; by place {via or 'none'}; by kind {kinds or 'none'}.\n"
        "- Routes and dependencies in the repository's own source (`fastapi/`) are zero: the "
        "framework implements routing, it does not declare routes. All of them come from tests.\n\n"
        "### Calls and how far a name reaches\n\n"
        f"A chunk lists the callees of its body, once each (median {_n(p50)}, 90th percentile "
        f"{_n(p90)}, at most {_n(biggest)} per chunk). Without type information a call such as "
        "`response.json()` cannot be tied to a definition, so the share resolved by name says how "
        "much a symbol graph can link without type inference; it is not a measure of the "
        "extraction.\n\n"
        + _table(["Calls", "Count", "Resolved by name", "`super()`", "Needs types"], calls)
        + "\n\n"
        + _table(["Category", "Source", "Tests"], categories)
        + f"\n\nImports listed per chunk: median {_n(ip50)}, 90th percentile {_n(ip90)}, "
        f"at most {_n(ibiggest)}.\n\n"
        "### Embedding text\n\n"
        "The text for the embedding model is the chunk text plus a header, the class context, the "
        f"used imports and, on later parts of a split unit, the decorators. It adds a median of "
        f"{_n(e50)} bytes (90th percentile {_n(e90)}, at most {_n(emax)}); "
        f"{_n(r.embedding_over_limit)} chunks end up above the {_n(r.max_chunk_bytes)}-byte limit, "
        "which applies to the chunk text alone.\n\n"
        "### Calls that register routes\n\n"
        "`add_*` calls add a route without a decorator and are not seen. `include_router` and "
        "`mount` attach a router or an app, often under a prefix, which changes the final path; "
        "the prefix is not applied. How many such calls there are:\n\n"
        + _table(["Call", "Source", "Tests"], registrations)
    )


def _ast_section(r: Phase1) -> str:
    rows = [[f"`{c.name}`", c.what, _n(c.compared), _n(len(c.mismatches))] for c in r.checks]
    notes = []
    for check in r.checks:
        for message in check.mismatches[:3]:
            notes.append(f"- `{check.name}`: {message}")
    differences = "\n\nFirst differences:\n\n" + "\n".join(notes) if notes else ""
    return (
        "## Comparison with Python's `ast`\n\n"
        "The chunker reads code with tree-sitter. Each check reads the same files with `ast`, "
        "which shares no code with it, works out what the chunks ought to say and compares "
        "(`coderag.eval.ast_check`). The line ranges matter most: they are what a citation "
        "will name.\n\n"
        + _table(["Check", "What is compared", "Compared", "Differences"], rows, left=(0, 1))
        + differences
    )


def _limits_section(r: Phase1) -> str:
    source_routes = r.fields["routes"][0]
    unresolved = _pct(_unresolved(r.calls["all"]), sum(r.calls["all"].values()))
    pruned = f"{_n(r.git.in_pruned_dirs)} `.py` files" if r.git is not None else "some `.py` files"
    added = sum(sum(v) for name, v in r.registrations.items() if name.startswith("add_"))
    attached = sum(sum(r.registrations.get(name, (0, 0))) for name in ("include_router", "mount"))
    pruned_dirs = ", ".join(f"`{d}`" for d in r.pruned_dirs if not d.startswith("."))
    return (
        "## Known limits\n\n"
        f"- **Not indexed:** {pruned} in {pruned_dirs} (the documentation's tutorial apps are in "
        "`docs_src/`). A question whose answer is there cannot be found.\n"
        f"- **Routes and dependencies exist only in tests** ({_n(source_routes)} source chunks "
        "have a route): enrichment helps questions about test apps, not about the framework "
        "itself.\n"
        '- **Routes are recognised by spelling** (`@x.get("/p")` with a literal path): the '
        "receiver is not checked, a router's prefix is not applied, and a path that is an "
        f"f-string or a variable gives no route. {_n(added)} `add_*` calls register routes "
        f"without a decorator and {_n(attached)} `include_router`/`mount` calls attach routers, "
        "none of which is followed.\n"
        "- **Dependencies** are read in four places (default, `Annotated`, `dependencies=`, a "
        "same-file alias); aliases from other files and other uses of `Depends(...)` are not.\n"
        f"- **Calls** are resolved by name only; {unresolved} need type information.\n"
        "- **The size limit is on the chunk text**; the embedding text is a little larger "
        f"({_n(r.embedding_over_limit)} chunks exceed the limit with it). Token counts are not "
        "measured yet.\n"
        "- **A single line longer than the limit** is kept whole "
        f"({_n(r.invariants['single-line chunks over the size limit (kept whole)'])} such "
        "chunks).\n"
        "- **`Doc(...)` texts** (the parameter documentation in FastAPI's signatures) are "
        "shortened in `signature` and are only in the chunk text.\n"
        "- **Names are matched by spelling:** an import is listed for a chunk that has a "
        "parameter or local variable with the same name."
    )


def _reproduce_section() -> str:
    return (
        "## Reproducing the numbers\n\n"
        "With the pinned clone in `data/repos/fastapi` (see the README):\n\n"
        "```bash\n"
        "uv run python -m coderag phase1-report --output reports/phase1.md\n"
        "```\n\n"
        "The command scans, parses and chunks the repository, runs every comparison and "
        "rewrites this file; use `--no-timings` to skip the timing run. Everything outside the "
        "timings block is deterministic, and `tests/test_phase1.py` fails when this file no "
        "longer matches what the command would print. The checks themselves also run as "
        "ordinary tests (`tests/test_chunking_fastapi.py`)."
    )
