"""The tables of the database (S22): what happened (`events`) and what was spent (`spend`).

Neither holds content: no question, no answer, no code. Counts, names of repositories and models,
codes and money. The migrations in `db/migrations` make these tables; a test keeps the two equal.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)

metadata = MetaData(
    naming_convention={
        "pk": "pk_%(table_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ix": "ix_%(table_name)s_%(column_0_name)s",
    }
)

# SQLite numbers rows by itself only for a column declared INTEGER.
_ID = BigInteger().with_variant(Integer, "sqlite")

events = Table(
    "events",
    metadata,
    Column("id", _ID, primary_key=True),
    Column("time", DateTime(timezone=True), nullable=False),  # UTC
    Column("kind", String(16), nullable=False),  # search, context, answer, judge
    Column("source", String(16), nullable=False),  # api, cli, eval, import
    Column("repo", String(200)),
    Column("mode", String(16)),  # of the search: hybrid, dense, sparse
    Column("status", String(32), nullable=False),  # ok, ANSWERED, NOT_FOUND or an error code
    Column("not_found", Boolean),  # nothing was found, or the answer says so
    Column("latency_ms", Integer),
    Column("results", Integer),  # hits of a search, blocks of a context
    Column("model", String(100)),
    Column("prompt_version", String(16)),
    Column("input_tokens", Integer),
    Column("output_tokens", Integer),
    Column("cache_write_tokens", Integer),
    Column("cache_read_tokens", Integer),
    Column("context_tokens", Integer),
    Column("embedding_tokens", Integer),
    Column("cost_usd", Float),  # at the list price, of what this request sent
    Column("paid_usd", Float),  # what counts against the spend limits
    Column("from_cache", Boolean),
    Column("citations", Integer),
    Column("invalid_citations", Integer),
    Column("request_id", String(100)),  # the model service's own id of the call
    Column("source_key", String(64)),  # of an imported log line, so it is taken once
    UniqueConstraint("source_key"),
    Index(None, "time"),
)

spend = Table(
    "spend",
    metadata,
    Column("id", _ID, primary_key=True),
    Column("time", DateTime(timezone=True), nullable=False),  # UTC
    Column("purpose", String(8)),  # use, eval; none for lines from before there were purposes
    Column("state", String(8), nullable=False),  # paid, or reserved while a call runs
    Column("model", String(100)),
    Column("amount_usd", Float, nullable=False),
    Column("source_key", String(64)),
    UniqueConstraint("source_key"),
    Index(None, "time"),
)
