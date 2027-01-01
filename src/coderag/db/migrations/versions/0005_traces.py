"""How many requests and tool calls a trace took (S31)."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.add_column("events", sa.Column("steps", sa.Integer))
    op.add_column("events", sa.Column("tool_calls", sa.Integer))


def downgrade() -> None:
    op.drop_column("events", "tool_calls")
    op.drop_column("events", "steps")
