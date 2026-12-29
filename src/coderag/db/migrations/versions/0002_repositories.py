"""The repository registry and the coverage of their files (S23)."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.create_table(
        "repos",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("root", sa.String(1000), nullable=False),
        sa.Column("collection", sa.String(200), nullable=False),
        sa.Column("docs_collection", sa.String(200), nullable=False),
        sa.Column("data_dir", sa.String(1000), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("collection", name="uq_repos_collection"),
        sa.UniqueConstraint("docs_collection", name="uq_repos_docs_collection"),
        sa.UniqueConstraint("data_dir", name="uq_repos_data_dir"),
    )
    op.create_table(
        "repo_files",
        sa.Column("repo", sa.String(64), primary_key=True),
        sa.Column("path", sa.String(1000), primary_key=True),
        sa.Column("tier", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32)),
        sa.Column("language", sa.String(16)),
        sa.Column("adapter", sa.String(32)),
        sa.Column("size_bytes", sa.BigInteger),
        sa.Column("sha256", sa.String(64)),
        sa.Column("chunks", sa.Integer, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("repo_files")
    op.drop_table("repos")
