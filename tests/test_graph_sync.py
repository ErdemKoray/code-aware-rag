import sqlite3
from contextlib import closing

import pytest
from graph_repo import write_repo

from coderag.graph.build import read_repository
from coderag.graph.sync import graph_difference, sync_graph

SIZES = (500_000, 4_000)


@pytest.fixture
def root(tmp_path):
    return write_repo(tmp_path / "repo")


def files_of(root):
    return read_repository(root, *SIZES)


def rows(db_path, sql):
    with closing(sqlite3.connect(db_path)) as db:
        return db.execute(sql).fetchall()


def test_a_missing_graph_is_made(root, tmp_path):
    db = tmp_path / "g.sqlite"

    result = sync_graph(files_of(root), db, source="fixture")

    assert result.status == "created" and result.files_added == len(files_of(root))
    assert rows(db, "SELECT COUNT(*) FROM files")[0][0] == len(files_of(root))
    assert rows(db, "SELECT value FROM meta WHERE key = 'source'") == [("fixture",)]
    assert not db.with_name("g.sqlite.tmp").exists()


def test_a_graph_that_matches_is_left_alone(root, tmp_path):
    db = tmp_path / "g.sqlite"
    sync_graph(files_of(root), db)
    stamp = db.stat().st_mtime_ns

    result = sync_graph(files_of(root), db)

    assert (result.status, result.files_added, result.files_changed, result.files_removed) == (
        "unchanged",
        0,
        0,
        0,
    )
    assert db.stat().st_mtime_ns == stamp


def test_a_changed_file_brings_the_graph_up_to_date(root, tmp_path):
    db = tmp_path / "g.sqlite"
    sync_graph(files_of(root), db)
    with (root / "pkg" / "helpers.py").open("a", encoding="utf-8", newline="\n") as file:
        file.write("\n\ndef brand_new(text):\n    return whisper(text)\n")

    result = sync_graph(files_of(root), db)

    assert (result.status, result.files_changed, result.files_added, result.files_removed) == (
        "rebuilt",
        1,
        0,
        0,
    )
    assert rows(db, "SELECT qualname FROM symbols WHERE qualname = 'brand_new'") == [("brand_new",)]
    assert sync_graph(files_of(root), db).status == "unchanged"


def test_a_deleted_file_leaves_no_trace_in_the_graph(root, tmp_path):
    db = tmp_path / "g.sqlite"
    sync_graph(files_of(root), db)
    assert (
        rows(
            db,
            "SELECT COUNT(*) FROM symbols s JOIN files f ON f.id = s.file_id "
            "WHERE f.path = 'pkg/helpers.py'",
        )[0][0]
        > 0
    )
    (root / "pkg" / "helpers.py").unlink()

    result = sync_graph(files_of(root), db)

    assert (result.status, result.files_removed) == ("rebuilt", 1)
    assert rows(db, "SELECT COUNT(*) FROM files WHERE path = 'pkg/helpers.py'")[0][0] == 0
    # nothing refers to a symbol that is gone: no call, base or dependency points at a missing id
    for table, column in (
        ("calls", "target_id"),
        ("inherits", "target_id"),
        ("depends", "target_id"),
        ("imports", "target_file_id"),
    ):
        target = "files" if column == "target_file_id" else "symbols"
        dangling = rows(
            db,
            f"SELECT COUNT(*) FROM {table} WHERE {column} IS NOT NULL "
            f"AND {column} NOT IN (SELECT id FROM {target})",
        )
        assert dangling == [(0,)], table
    assert (
        rows(db, "SELECT COUNT(*) FROM symbols WHERE qualname IN ('shout', 'whisper')")[0][0] == 0
    )
    # the calls into the deleted file are still there, but no longer tied to a definition
    assert rows(db, "SELECT COUNT(*) FROM calls WHERE callee IN ('loud', 'shout')")[0][0] > 0
    assert (
        rows(db, "SELECT COUNT(*) FROM calls WHERE callee = 'loud' AND target_id IS NOT NULL")[0][0]
        == 0
    )


def test_a_new_file_is_added(root, tmp_path):
    db = tmp_path / "g.sqlite"
    sync_graph(files_of(root), db)
    (root / "pkg" / "extra.py").write_text("def extra():\n    return 1\n", encoding="utf-8")

    result = sync_graph(files_of(root), db)

    assert (result.status, result.files_added) == ("rebuilt", 1)
    assert rows(db, "SELECT COUNT(*) FROM files WHERE path = 'pkg/extra.py'")[0][0] == 1


def test_a_failed_build_keeps_the_old_graph(root, tmp_path, monkeypatch):
    db = tmp_path / "g.sqlite"
    sync_graph(files_of(root), db)
    before = db.read_bytes()
    (root / "pkg" / "helpers.py").unlink()

    def broken(files, path, *, source=""):
        path.write_bytes(b"half a graph")
        raise RuntimeError("boom")

    monkeypatch.setattr("coderag.graph.sync.build_graph", broken)
    with pytest.raises(RuntimeError):
        sync_graph(files_of(root), db)

    assert db.read_bytes() == before
    assert not db.with_name("g.sqlite.tmp").exists()


def test_a_graph_of_another_schema_is_made_again(root, tmp_path):
    db = tmp_path / "g.sqlite"
    sync_graph(files_of(root), db)
    with closing(sqlite3.connect(db)) as connection:
        connection.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
        connection.commit()

    assert graph_difference(files_of(root), db).status == "created"
    assert sync_graph(files_of(root), db).status == "created"
    assert rows(db, "SELECT value FROM meta WHERE key = 'schema_version'") != [("0",)]


def test_looking_at_the_difference_changes_nothing(root, tmp_path):
    db = tmp_path / "g.sqlite"
    sync_graph(files_of(root), db)
    (root / "pkg" / "helpers.py").unlink()
    before = db.read_bytes()

    result = graph_difference(files_of(root), db)

    assert (result.status, result.files_removed) == ("rebuilt", 1)
    assert db.read_bytes() == before


def test_another_alias_in_the_configuration_builds_the_graph_again(tmp_path):
    root, db = tmp_path / "web", tmp_path / "g.sqlite"
    for folder in ("old", "new"):
        (root / folder).mkdir(parents=True)
        (root / folder / "api.ts").write_text("export function load() {}\n")
    (root / "main.ts").write_text('import { load } from "@/api";\nload();\n')

    def aliased(folder):
        text = f'{{"compilerOptions": {{"paths": {{"@/*": ["./{folder}/*"]}}}}}}'
        (root / "tsconfig.json").write_text(text)
        return read_repository(root, *SIZES, "all")

    query = (
        "SELECT f.path FROM calls c JOIN symbols s ON s.id = c.target_id"
        " JOIN files f ON f.id = s.file_id"
    )
    sync_graph(aliased("old"), db)
    assert rows(db, query) == [("old/api.ts",)]
    assert sync_graph(aliased("old"), db).status == "unchanged"

    result = sync_graph(aliased("new"), db)

    assert (result.status, result.files_changed) == ("rebuilt", 1)
    assert rows(db, query) == [("new/api.ts",)]
    assert rows(db, "SELECT path FROM config_files") == [("tsconfig.json",)]
    assert ("tsconfig.json",) not in rows(db, "SELECT path FROM files")
