"""Alembic's entry point. The connection is given by `coderag.db.migrate.upgrade`."""

from alembic import context

from coderag.db.tables import metadata

context.configure(connection=context.config.attributes["connection"], target_metadata=metadata)
with context.begin_transaction():
    context.run_migrations()
