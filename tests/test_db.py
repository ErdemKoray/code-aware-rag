"""The migrations make the tables the code writes to, on SQLite and on PostgreSQL (S22)."""

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from ledger_helpers import settings_of
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable
from typer.testing import CliRunner

from coderag.cli import app
from coderag.db import MIGRATIONS, engine_for, upgrade
from coderag.db.tables import events, jobs, metadata, repo_files, repos, spend


def test_the_migrated_database_has_exactly_the_tables_of_the_code(tmp_path):
    engine = engine_for(settings_of(tmp_path))

    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), metadata)

    assert differences == []


def test_upgrading_twice_changes_nothing(tmp_path):
    engine = engine_for(settings_of(tmp_path))

    upgrade(engine)
    upgrade(engine)

    with engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_revision()
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    assert current == ScriptDirectory.from_config(config).get_current_head() == "0004"


def test_the_tables_are_ones_postgresql_takes():
    made = "".join(
        str(CreateTable(table).compile(dialect=postgresql.dialect()))
        for table in metadata.sorted_tables
    )

    assert "TIMESTAMP WITH TIME ZONE" in made and "BIGSERIAL" in made


def test_no_table_has_room_for_content():
    tables = (events, spend, repos, repo_files, jobs)
    names = {column.name for table in tables for column in table.columns}

    assert not names & {"question", "query", "answer", "text", "context", "prompt"}


def test_db_upgrade_makes_the_tables_and_takes_in_the_old_logs(monkeypatch, tmp_path):
    log = tmp_path / "answer_log.jsonl"  # the path the tests' settings give
    log.write_text(
        '{"time": "2026-03-15T09:00:00+00:00", "purpose": "use", "paid_usd": 0.01}\n',
        encoding="utf-8",
    )
    runner = CliRunner()

    first = runner.invoke(app, ["db", "upgrade"])
    second = runner.invoke(app, ["db", "upgrade"])

    assert first.exit_code == second.exit_code == 0, first.output
    assert "1 lines read" in first.stdout and "0 added" in second.stdout


def test_db_upgrade_says_when_the_database_cannot_be_reached(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://rag:secret-password@127.0.0.1:1/none")

    result = CliRunner().invoke(app, ["db", "upgrade"])

    assert result.exit_code == 2 and "DATABASE_URL" in result.stderr
    assert "secret-password" not in result.output
