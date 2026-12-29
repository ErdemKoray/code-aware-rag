"""A repository with a `src` layout: its code is imported without the `src` folder (S20)."""

from pathlib import Path

from coderag.adapters.python.modules import ModuleMap
from coderag.graph.build import build_graph, read_repository
from coderag.graph.schema import open_graph

FILES = {
    "src/pkg/__init__.py": "from .core import Base\n",
    "src/pkg/core.py": "class Base:\n    pass\n\n\ndef run():\n    return 1\n",
    "tests/test_core.py": (
        "import pkg\nfrom pkg.core import run\n\n\n"
        "class Mine(pkg.Base):\n    pass\n\n\ndef test_run():\n    assert run() == 1\n"
    ),
}


def test_absolute_imports_of_a_src_package_lead_to_its_files(tmp_path: Path):
    for name, text in FILES.items():
        (tmp_path / "repo" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "repo" / name).write_text(text, encoding="utf-8")
    build_graph(read_repository(tmp_path / "repo", 500_000, 4_000), tmp_path / "g.sqlite")
    graph = open_graph(tmp_path / "g.sqlite")

    target = "SELECT s.qualname FROM symbols s WHERE s.id = x.target_id"
    calls = graph.execute(
        f"SELECT x.resolution, ({target}) FROM calls x WHERE x.callee = 'run'"
    ).fetchall()
    bases = graph.execute("SELECT resolution, base FROM inherits").fetchall()
    graph.close()

    assert [tuple(row) for row in calls] == [("symbol", "run")]
    assert [tuple(row) for row in bases] == [("symbol", "pkg.Base")]


def test_the_alias_is_only_made_for_a_src_folder_that_is_not_a_package():
    layout = ModuleMap(["src/pkg/a.py", "pkg/b.py"])
    package = ModuleMap(["src/__init__.py", "src/pkg/a.py"])

    assert layout.path_of("pkg.a") == "src/pkg/a.py" and layout.path_of("src.pkg.a") is not None
    assert package.path_of("pkg.a") is None


def test_a_module_outside_src_wins_over_the_same_name_inside_it():
    modules = ModuleMap(["src/pkg/a.py", "pkg/a.py"])

    assert modules.path_of("pkg.a") == "pkg/a.py"
