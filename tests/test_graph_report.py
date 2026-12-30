from collections.abc import Iterator
from pathlib import Path

import pytest
from graph_repo import write_repo
from typer.testing import CliRunner

from coderag.cli import app
from coderag.config import Settings
from coderag.eval.markdown import TIMINGS_END, TIMINGS_START, strip_timings
from coderag.graph.build import build_graph, read_repository, repository_revision
from coderag.graph.report import (
    GraphStats,
    measure_build,
    measure_graph,
    render_graph_report,
)
from coderag.graph.schema import open_graph

SIZES = (500_000, 4_000)
REPORT = Path(__file__).resolve().parents[1] / "reports" / "graph.md"
runner = CliRunner()


@pytest.fixture(scope="module")
def stats(tmp_path_factory) -> Iterator[GraphStats]:
    root = write_repo(tmp_path_factory.mktemp("repo"))
    path = tmp_path_factory.mktemp("db") / "graph.sqlite"
    build_graph(read_repository(root, *SIZES), path, source="fixture")
    connection = open_graph(path)
    yield measure_graph(connection)
    connection.close()


# --- the numbers of the fixture repository, which are known -------------------


def test_size_and_symbols(stats):
    assert stats.source == "fixture" and stats.schema_version == "3"
    assert stats.rows == {
        "files": 8,
        "symbols": 28,
        "imports": 21,
        "calls": 24,
        "inherits": 2,
        "routes": 3,
        "depends": 7,
    }
    assert stats.symbol_kinds == {
        "alias": (2, 0),
        "class": (3, 0),
        "function": (8, 2),
        "method": (5, 0),
        "module": (7, 1),
    }


def test_where_imports_lead(stats):
    assert stats.imports == {
        "a file of the repository": 11,
        "the standard library": 4,
        "another library": 6,
    }


def test_call_resolutions_by_the_callers_file(stats):
    assert stats.calls == {
        "symbol": (10, 1),
        "builtin": (5, 0),
        "stdlib": (2, 0),
        "external": (3, 1),
        "instance": (2, 0),
    }
    assert stats.call_total == 24
    assert stats.calls_known == 22
    assert stats.top_unresolved == (
        ("session.close", "instance", 1),
        ("text.upper", "instance", 1),
    )


def test_inheritance(stats):
    assert stats.inherits == {"symbol": 2}
    assert (stats.classes, stats.classes_with_bases) == (3, 2)
    assert stats.inheritance_depths == {0: 1, 1: 1, 2: 1}
    assert stats.deepest_class == "app/main.py::Local"
    assert stats.top_bases == (("pkg/core.py::Base", 1), ("pkg/core.py::Child", 1))


def test_endpoints_and_their_dependencies(stats):
    assert (stats.routes, stats.endpoints, stats.nested_routes) == (3, 2, 1)
    assert stats.endpoints_with_dependencies == 2
    assert stats.endpoint_dependency_via == {"default": 2, "alias": 2}
    assert stats.endpoint_dependency_resolution == {"symbol": 3, "unknown": 1}
    assert stats.other_dependencies == 3  # two alias definitions and the one inside a test
    assert stats.dependency_depths == {1: 2}
    assert stats.most_reachable == 1
    assert stats.shared_dependencies == (
        ("app/deps.py::get_session", 1),
        ("app/other_deps.py::get_other", 1),
    )


def test_names_several_files_define_and_the_alias_collision(stats):
    assert (stats.names_in_several_files, stats.definition_names) == (2, 17)
    assert stats.top_shared_names == (("SessionDep", 2), ("go", 2))
    assert stats.alias_symbols == 2
    assert stats.colliding_aliases == ("SessionDep",)
    assert stats.alias_uses_in_other_files == 2


def test_dependency_levels_count_dependencies_of_dependencies(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text(
        "from fastapi import Depends\n\n\n"
        "def leaf():\n    pass\n\n\n"
        "def middle(x=Depends(leaf)):\n    pass\n\n\n"
        "def top(y=Depends(middle), z=Depends(leaf)):\n    pass\n\n\n"
        '@app.get("/a")\ndef a(t=Depends(top)):\n    pass\n\n\n'
        '@app.get("/b")\ndef b(t=Depends(leaf)):\n    pass\n\n\n'
        '@app.get("/c")\ndef c():\n    pass\n\n\n'
        "def loop_one(x=Depends(loop_two)):\n    pass\n\n\n"
        "def loop_two(x=Depends(loop_one)):\n    pass\n\n\n"
        '@app.get("/d")\ndef d(t=Depends(loop_one)):\n    pass\n',
        encoding="utf-8",
    )
    build_graph(read_repository(root, *SIZES), tmp_path / "g.sqlite")
    connection = open_graph(tmp_path / "g.sqlite")

    found = measure_graph(connection)

    # a: top -> middle -> leaf is three levels; b: one; c: none; d: a cycle that ends.
    assert found.dependency_depths == {0: 1, 1: 1, 2: 1, 3: 1}
    assert found.most_reachable == 3


def test_a_repository_without_routes_or_classes_measures_to_zeros(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text("x = 1\n", encoding="utf-8")
    build_graph(read_repository(root, *SIZES), tmp_path / "g.sqlite")

    found = measure_graph(open_graph(tmp_path / "g.sqlite"))

    assert (found.endpoints, found.classes, found.alias_symbols) == (0, 0, 0)
    assert found.dependency_depths == {} and found.inheritance_depths == {}
    assert "0.0%" in render_graph_report(found)


# --- the report ---------------------------------------------


def test_the_report_has_every_section_in_order(stats):
    report = render_graph_report(stats)

    headings = [line for line in report.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Summary",
        "## Size",
        "## Calls",
        "## Inheritance",
        "## Endpoints and dependencies",
        "## Names that several files define",
        "## Known limits",
        "## Timings",
        "## Reproducing the numbers",
    ]
    assert "Built from: `fixture`, schema version 3" in report
    assert "- Calls: 91.7% are tied to a target (45.8% to a definition of the repository)" in report
    assert report.endswith("\n") and not report.endswith("\n\n")


def test_the_report_is_the_same_every_time_apart_from_its_timings(stats, tmp_path):
    root = write_repo(tmp_path / "repo")

    first = render_graph_report(stats, measure_build(root, tmp_path / "g.sqlite", SIZES, runs=1))
    second = render_graph_report(stats, measure_build(root, tmp_path / "g.sqlite", SIZES, runs=1))

    assert strip_timings(first) == strip_timings(second)
    assert "Not measured in this run." in render_graph_report(stats)


def test_the_timings_block_has_the_times_between_markers(stats, tmp_path):
    root = write_repo(tmp_path / "repo")
    timings = measure_build(root, tmp_path / "g.sqlite", SIZES, runs=2)

    report = render_graph_report(stats, timings)

    assert timings.runs == 2 and timings.read > 0 and timings.build > 0
    block = report[report.index(TIMINGS_START) : report.index(TIMINGS_END)]
    assert "| scan and chunking |" in block and "| graph from the chunks |" in block


# --- the command ---------------------------------------------


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")


def test_the_command_builds_measures_and_prints(tmp_path):
    root = write_repo(tmp_path / "repo")
    db = tmp_path / "graph.sqlite"

    result = runner.invoke(
        app, ["graph-report", "--no-timings", "--db", str(db)], env={"REPO_PATH": str(root)}
    )

    assert result.exit_code == 0
    assert result.output.startswith("# Symbol graph report")
    assert "| `symbols` | 28 |" in result.output
    assert db.is_file()


def test_the_command_writes_a_file_and_measures_timings_by_default(tmp_path):
    root = write_repo(tmp_path / "repo")
    target = tmp_path / "out" / "graph.md"

    result = runner.invoke(
        app,
        [
            "graph-report",
            "--db",
            str(tmp_path / "g.sqlite"),
            "-o",
            str(target),
        ],
        env={"REPO_PATH": str(root)},
    )

    assert result.exit_code == 0 and "Wrote" in result.output
    written = target.read_text(encoding="utf-8")
    assert "\r" not in written and "| scan and chunking |" in written


def test_the_command_fails_for_a_missing_directory(tmp_path):
    result = runner.invoke(app, ["graph-report"], env={"REPO_PATH": str(tmp_path / "nope")})

    assert result.exit_code == 2 and "is not a directory" in result.output


# --- the committed report ---------------------------------------------


def test_the_committed_report_is_what_the_command_prints_now(tmp_path):
    settings = Settings()
    root = settings.repo_path
    if not root.is_dir():
        pytest.skip(f"FastAPI clone not found at {root}")
    if not REPORT.exists():
        pytest.fail(
            "reports/graph.md is missing; run: "
            "uv run python -m coderag graph-report -o reports/graph.md"
        )
    sizes = (settings.max_file_size_bytes, settings.max_chunk_bytes)
    path = tmp_path / "graph.sqlite"
    build_graph(read_repository(root, *sizes), path, source=repository_revision(root))
    connection = open_graph(path)
    try:
        fresh = render_graph_report(measure_graph(connection))
    finally:
        connection.close()

    committed = REPORT.read_text(encoding="utf-8")
    assert strip_timings(fresh) == strip_timings(committed)
    assert "Generated " in committed and "Not measured" not in committed
