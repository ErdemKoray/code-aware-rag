"""`rag repo` and `rag index` with registered repositories: code and documentation, the record of
the files, the separation of two repositories and the removal of one."""

from pathlib import Path

import pytest
from conftest import PRIVATE_FILES
from qdrant_client import QdrantClient
from sqlalchemy import select
from typer.testing import CliRunner

from coderag import cli
from coderag.config import Settings
from coderag.coverage import Reason, Tier
from coderag.db import engine_for
from coderag.db.tables import events, repo_files
from coderag.embed.fake import FakeEmbedder
from coderag.repos import Registry

runner = CliRunner()

DIM = 16

SOURCES = {
    "alpha": {
        "app/alpha_core.py": b"def alpha_parse(text):\n    return text.split()\n",
        "tests/test_alpha.py": b"def test_alpha():\n    assert True\n",
        "README.md": b"# Alpha\n\n## Install\n\nRun `pip install alpha-zebra`.\n",
        "docs/en/index.md": b"# Guide\n\nText.\n",
        "docs/de/index.md": b"# Uebersetzung\n\nText.\n",
    },
    "beta": {
        "lib/beta_core.py": b"def beta_render(rows):\n    return len(rows)\n",
        "README.md": b"# Beta\n\n## Install\n\nRun `pip install beta-walrus`.\n",
    },
}


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    for name in ("REPO_PATH", "QDRANT_COLLECTION", "DEFAULT_REPO"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("EMBEDDING_DIM", str(DIM))
    assert set(PRIVATE_FILES) >= {"INDEX_DIR", "DOCS_MANIFEST_PATH"}
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=DIM))


def write(tmp_path: Path, name: str) -> Path:
    root = tmp_path / "sources" / name
    for file, data in SOURCES[name].items():
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        (root / file).write_bytes(data)
    return root


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def run(*args: str):
    return runner.invoke(cli.app, list(args))


def ok(*args: str) -> str:
    result = run(*args)
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture
def two(tmp_path) -> dict[str, Path]:
    roots = {name: write(tmp_path, name) for name in ("alpha", "beta")}
    for name, root in roots.items():
        ok("repo", "add", name, str(root))
        ok("index", "--repo", name)
    return roots


def count(tmp_path: Path, collection: str) -> int:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    try:
        if not client.collection_exists(collection):
            return 0
        return client.count(collection, exact=True).count
    finally:
        client.close()


def recorded(repo_id: str):
    return {e.path: e for e in Registry.from_settings(Settings()).coverage(repo_id)}


def test_code_and_documentation_go_into_a_collection_each(two, tmp_path):
    assert count(tmp_path, "repo_alpha") > 0
    assert count(tmp_path, "repo_alpha_docs") > 0
    assert count(tmp_path, "repo_beta_docs") > 0

    again = ok("index", "--repo", "alpha")

    assert "embedded now:   0" in again
    assert "0 embedded now" in again  # the documentation too


def test_every_file_is_recorded_with_its_tier_or_reason(two):
    files = recorded("alpha")

    assert set(files) == set(SOURCES["alpha"])
    assert files["app/alpha_core.py"].tier is Tier.CODE and files["app/alpha_core.py"].chunks > 0
    assert files["README.md"].tier is Tier.DOCS and files["README.md"].chunks > 0
    assert files["docs/de/index.md"].reason is Reason.TRANSLATION
    shown = ok("repo", "coverage", "alpha")
    assert "translation" in shown
    listed = ok("repo", "coverage", "alpha", "--reason", "translation")
    assert listed.split() == ["translation", "docs/de/index.md"]


def test_tests_left_out_are_recorded_as_left_out(two):
    ok("index", "--repo", "alpha", "--no-tests", "--allow-removal")

    assert recorded("alpha")["tests/test_alpha.py"].reason is Reason.TESTS_LEFT_OUT


def test_no_docs_leaves_the_documentation_index_and_its_record(two, tmp_path):
    before = count(tmp_path, "repo_alpha_docs")
    (two["alpha"] / "README.md").write_bytes(b"# Alpha\n\nChanged.\n")
    (two["alpha"] / "NEW.md").write_bytes(b"# New\n\nText.\n")

    ok("index", "--repo", "alpha", "--no-docs")

    assert count(tmp_path, "repo_alpha_docs") == before
    files = recorded("alpha")
    assert files["README.md"].tier is Tier.DOCS
    assert files["NEW.md"].reason is Reason.NOT_INDEXED


def test_a_token_cap_refuses_the_run_before_anything_is_stored(tmp_path):
    ok("repo", "add", "alpha", str(write(tmp_path, "alpha")))

    result = run("index", "--repo", "alpha", "--max-tokens", "1")

    assert result.exit_code != 0 and "more than the 1 allowed" in result.output
    assert count(tmp_path, "repo_alpha") == 0 and count(tmp_path, "repo_alpha_docs") == 0


def test_a_dry_run_counts_the_documentation_and_writes_nothing(tmp_path):
    ok("repo", "add", "alpha", str(write(tmp_path, "alpha")))

    shown = ok("index", "--repo", "alpha", "--dry-run")

    assert "documentation:" in shown and "in all: about" in shown
    assert count(tmp_path, "repo_alpha") == 0 and recorded("alpha") == {}


def test_one_repository_never_shows_another(two):
    found = ok("search", "install alpha_parse alpha_core", "--repo", "beta", "--sparse-only")
    assert "alpha" not in found.split("\n", 1)[1]
    missing = run("symbol", "alpha_parse", "--repo", "beta")
    assert missing.exit_code != 0
    assert "alpha_core" in ok("symbol", "alpha_parse", "--repo", "alpha")


def test_the_documentation_is_searched_and_comes_with_the_context_of_a_question(two):
    found = ok(
        "search", "pip install walrus", "--repo", "beta", "--sparse-only", "--sources", "docs"
    )
    assert "README.md" in found and "beta_core" not in found
    usual = ok("context", "beta_render", "--repo", "beta")
    assert "lib/beta_core.py" in usual and "README.md" in usual  # on top, unless told not to
    code = ok("context", "beta_render", "--repo", "beta", "--sources", "code")
    assert "lib/beta_core.py" in code and "README.md" not in code
    both = ok("context", "beta_render", "--repo", "beta", "--sources", "all")
    assert "lib/beta_core.py" in both and "README.md" in both
    docs = ok("context", "beta_render", "--repo", "beta", "--sources", "docs")
    assert "README.md" in docs and "beta_core" not in docs
    assert run("context", "x", "--repo", "beta", "--sources", "nope").exit_code == 2


def test_an_unknown_repository_is_said_so(two):
    result = run("search", "anything", "--repo", "gamma", "--sparse-only")

    assert result.exit_code == 2 and "no repository 'gamma'" in result.output


def test_the_list_names_each_repository(two):
    shown = ok("repo", "list")

    assert "alpha" in shown and "repo_beta_docs" in shown


def rows(table, repo_id: str) -> int:
    with engine_for(Settings()).begin() as connection:
        return len(connection.execute(select(table).where(table.c.repo == repo_id)).all())


def test_removing_a_repository_leaves_nothing_of_it(two, tmp_path):
    ok("search", "alpha_parse", "--repo", "alpha", "--sparse-only")
    data = tmp_path / "index" / "repos" / "alpha"
    assert (data / "manifest.sqlite").is_file() and (data / "graph.sqlite").is_file()
    assert rows(events, "alpha") > 0 and rows(repo_files, "alpha") > 0
    sources = {name: snapshot(root) for name, root in two.items()}
    others = count(tmp_path, "repo_beta"), count(tmp_path, "repo_beta_docs")

    removed = ok("repo", "remove", "alpha", "--yes")

    assert "repo_alpha, repo_alpha_docs" in removed
    assert count(tmp_path, "repo_alpha") == 0 and count(tmp_path, "repo_alpha_docs") == 0
    assert not (tmp_path / "qdrant" / "collection" / "repo_alpha").exists()
    assert not (tmp_path / "qdrant" / "collection" / "repo_alpha_docs").exists()
    assert not data.exists()
    assert rows(events, "alpha") == 0 and rows(repo_files, "alpha") == 0
    assert "alpha" not in ok("repo", "list")
    assert {name: snapshot(root) for name, root in two.items()} == sources
    assert (count(tmp_path, "repo_beta"), count(tmp_path, "repo_beta_docs")) == others
    assert "beta_core" in ok("symbol", "beta_render", "--repo", "beta")


def test_removing_takes_an_old_local_index_of_the_repository_with_it(two, tmp_path):
    old = tmp_path / "index" / "repos" / "alpha" / "qdrant"
    (old / "collection").mkdir(parents=True)
    (old / "meta.json").write_text("{}", encoding="utf-8")

    ok("repo", "remove", "alpha", "--yes")

    assert not old.parent.exists()
    assert count(tmp_path, "repo_beta") > 0


def test_removing_asks_first(two):
    result = runner.invoke(cli.app, ["repo", "remove", "alpha"], input="n\n")

    assert result.exit_code != 0
    assert "alpha" in ok("repo", "list")
