"""What is read of a repository, its collection of sections, and the secrets masked (S26)."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.add_column(
        "repos", sa.Column("scope", sa.String(16), nullable=False, server_default="adapters")
    )
    op.add_column("repos", sa.Column("sections_collection", sa.String(200)))
    op.execute("UPDATE repos SET sections_collection = collection || '_sections'")
    op.create_index("uq_repos_sections_collection", "repos", ["sections_collection"], unique=True)
    op.add_column("repo_files", sa.Column("masked", sa.Integer, nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("repo_files", "masked")
    op.drop_index("uq_repos_sections_collection", "repos")
    op.drop_column("repos", "sections_collection")
    op.drop_column("repos", "scope")
