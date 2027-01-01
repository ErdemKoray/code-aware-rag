"""A new version of a reader is noticed: said until the files are read again, and read again by the
next index run (S26). Until sprint 25 a graph stayed as the old reader had made it, silently."""

import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_cli_jobs import DIM, MODEL, QUESTION, invoke, setup  # noqa: F401  (the fixture)

from coderag import cli
from coderag.adapters.markdown import MarkdownAdapter
from coderag.adapters.python.adapter import PythonAdapter
from coderag.adapters.python.fastapi import FastApiExtractor
from coderag.adapters.versions import reader_of
from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.generate.fake import FakeGenerator
from coderag.repos import index_warning, open_repo
from coderag.repos.stale import outdated_files


@pytest.fixture
def embedder(setup, monkeypatch):  # noqa: F811
    (setup / "repo" / "README.md").write_text("# Title\n\nSome text.\n", encoding="utf-8")
    made = FakeEmbedder(dim=DIM, model=MODEL)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: made)
    assert invoke("index").exit_code == 0
    assert index_warning(open_repo(Settings(_env_file=None))) is None
    return made


def rows(path, sql):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(sql).fetchall()


@pytest.mark.parametrize(
    ("part", "said"),
    [
        (PythonAdapter, "by python-ast"),
        (FastApiExtractor, "by python-ast"),
        (MarkdownAdapter, "1 by markdown-sections"),
    ],
)
def test_a_new_version_is_said_and_the_next_run_reads_again(embedder, monkeypatch, part, said):
    monkeypatch.setattr(part, "version", part.version + 1)
    calls = embedder.stats.calls

    for command in (["search", QUESTION], ["context", QUESTION], ["ask", QUESTION]):
        result = invoke(*command)
        assert result.exit_code == 0, result.output
        assert "is stale" in result.stderr and said in result.stderr
        assert "is stale" not in result.stdout
    asked = embedder.stats.calls

    run = invoke("index")

    assert run.exit_code == 0, run.output
    python = part is not MarkdownAdapter
    assert ("read again by another version of their reader" in run.output) == python
    # the chunks are the same as before, so nothing is paid for
    assert embedder.stats.calls == asked >= calls
    assert "Warning" not in invoke("search", QUESTION).stderr
    assert "graph:   up to date" in invoke("index").output


def test_the_versions_are_kept_with_every_file(embedder):
    settings = open_repo(Settings(_env_file=None))
    python = reader_of(PythonAdapter(), settings.max_chunk_bytes)
    assert (
        f"fastapi={FastApiExtractor.version}" in python.version
        and "tree-sitter-python=" in python.version
    )

    kept = rows(settings.manifest_path, "SELECT path, reader, version FROM readers")
    in_graph = rows(
        settings.graph_db_path,
        "SELECT f.path, r.reader, r.version FROM readers r JOIN files f ON f.id = r.file_id",
    )

    assert sorted(kept) == sorted(in_graph) and kept
    assert {row[1:] for row in kept} == {(python.name, python.version)}
    assert [row[:2] for row in rows(settings.docs_manifest_path, "SELECT * FROM readers")] == [
        ("README.md", "markdown-sections")
    ]


def test_another_chunk_size_makes_the_index_stale(embedder):
    settings = open_repo(Settings(_env_file=None))
    found = outdated_files(settings.model_copy(update={"max_chunk_bytes": 100}))
    assert found is not None and set(found) == {"python-ast", "markdown-sections"}


def test_an_index_from_before_the_versions_were_kept_is_read_and_said_to_be_stale(embedder):
    settings = open_repo(Settings(_env_file=None))
    for path in (settings.manifest_path, settings.graph_db_path):
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("DROP TABLE readers")
            connection.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
            connection.commit()

    result = invoke("context", QUESTION)

    assert result.exit_code == 0, result.output
    assert "stale: it was made before the versions of the readers were kept" in result.stderr
    assert "graph:   was built again" in invoke("index").output
    assert "Warning" not in invoke("context", QUESTION).stderr


def test_the_api_says_it_too(embedder, monkeypatch):
    from coderag.api.app import create_app
    from coderag.service.engine import Engine

    monkeypatch.setattr(PythonAdapter, "version", PythonAdapter.version + 1)
    with TestClient(
        create_app(
            Engine(Settings(_env_file=None), lambda _: embedder, lambda _s, _m: FakeGenerator())
        )
    ) as client:
        assert "is stale" in client.get("/repos/repo").json()["warning"]
