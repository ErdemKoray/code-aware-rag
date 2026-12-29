"""The first tables: the event record and the spend ledger (S22)."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None

_ID = sa.BigInteger().with_variant(sa.Integer, "sqlite")


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("id", _ID, primary_key=True),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("repo", sa.String(200)),
        sa.Column("mode", sa.String(16)),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("not_found", sa.Boolean),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("results", sa.Integer),
        sa.Column("model", sa.String(100)),
        sa.Column("prompt_version", sa.String(16)),
        sa.Column("input_tokens", sa.Integer),
        sa.Column("output_tokens", sa.Integer),
        sa.Column("cache_write_tokens", sa.Integer),
        sa.Column("cache_read_tokens", sa.Integer),
        sa.Column("context_tokens", sa.Integer),
        sa.Column("embedding_tokens", sa.Integer),
        sa.Column("cost_usd", sa.Float),
        sa.Column("paid_usd", sa.Float),
        sa.Column("from_cache", sa.Boolean),
        sa.Column("citations", sa.Integer),
        sa.Column("invalid_citations", sa.Integer),
        sa.Column("request_id", sa.String(100)),
        sa.Column("source_key", sa.String(64)),
        sa.UniqueConstraint("source_key", name="uq_events_source_key"),
    )
    op.create_index("ix_events_time", "events", ["time"])
    op.create_table(
        "spend",
        sa.Column("id", _ID, primary_key=True),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purpose", sa.String(8)),
        sa.Column("state", sa.String(8), nullable=False),
        sa.Column("model", sa.String(100)),
        sa.Column("amount_usd", sa.Float, nullable=False),
        sa.Column("source_key", sa.String(64)),
        sa.UniqueConstraint("source_key", name="uq_spend_source_key"),
    )
    op.create_index("ix_spend_time", "spend", ["time"])


def downgrade() -> None:
    op.drop_table("spend")
    op.drop_table("events")
