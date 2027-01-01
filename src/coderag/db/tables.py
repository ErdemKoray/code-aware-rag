"""The tables of the database: what happened (`events`) and what was spent (`spend`, S22), the
registered repositories (`repos`) and what became of each of their files (`repo_files`, S23), and
the index jobs (`jobs`, S24).

None holds content: no question, no answer, no code. Counts, names and paths of repositories,
files and models, codes and money. The migrations in `db/migrations` make these tables; a test
keeps the two equal.
"""

from sqlalchemy import (
    JSON,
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
    text,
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
    Column("kind", String(16), nullable=False),  # search, context, answer, judge, trace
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
    Column("steps", Integer),  # requests to the model of a trace
    Column("tool_calls", Integer),  # tools that a trace used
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

repos = Table(
    "repos",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("root", String(1000), nullable=False),  # the source folder
    Column("collection", String(200), nullable=False),  # of the code
    Column("docs_collection", String(200), nullable=False),
    Column("data_dir", String(1000), nullable=False),  # manifests, graph, caches
    Column("created", DateTime(timezone=True), nullable=False),  # UTC
    # Since when the indexes lack part of the repository: a run began to write and did not finish.
    Column("incomplete_since", DateTime(timezone=True)),
    # What is read of it: `adapters` or `all` (S26). Repositories from before keep the first.
    Column("scope", String(16), nullable=False, server_default="adapters"),
    Column("sections_collection", String(200)),  # of YAML, JSON, SQL, ... (S26)
    UniqueConstraint("collection"),
    UniqueConstraint("docs_collection"),
    UniqueConstraint("data_dir"),
    Index("uq_repos_sections_collection", "sections_collection", unique=True),
)

repo_files = Table(
    "repo_files",
    metadata,
    Column("repo", String(64), primary_key=True),
    Column("path", String(1000), primary_key=True),
    Column("tier", String(16), nullable=False),  # code, docs, basic, sections, excluded
    Column("reason", String(32)),  # why it is excluded
    Column("language", String(16)),
    Column("adapter", String(32)),  # what reads it
    Column("size_bytes", BigInteger),
    Column("sha256", String(64)),  # of the indexed files outside the graph
    Column("chunks", Integer, nullable=False),
    Column("masked", Integer, nullable=False, server_default="0"),  # secrets taken out (S26)
)

_ACTIVE = text("state IN ('queued', 'running')")

jobs = Table(
    "jobs",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("repo", String(64), nullable=False),  # "" when the settings name no repository
    Column("runner", String(8), nullable=False),  # who runs it: worker, api or cli
    Column("state", String(16), nullable=False),  # queued, running, succeeded, failed, cancelled
    Column("options", JSON, nullable=False),
    Column("phase", String(16)),  # of a running job: reading, code, docs, sections
    Column("done", Integer, nullable=False),  # chunks
    Column("total", Integer, nullable=False),
    Column("tokens", BigInteger, nullable=False),  # embedding tokens, over all attempts
    Column("attempts", Integer, nullable=False),
    Column("cancel_requested", Boolean, nullable=False),
    Column("recreated", JSON, nullable=False),  # collections a --recreate job has made anew
    Column("worker", String(100)),  # which thread of which process holds it
    Column("heartbeat", DateTime(timezone=True)),  # UTC; the lease of the holder
    Column("retry_at", DateTime(timezone=True)),  # not to be taken before
    Column("error_code", String(32)),
    Column("error_detail", String(2000)),
    Column("result", JSON),  # counts
    Column("created", DateTime(timezone=True), nullable=False),
    Column("started", DateTime(timezone=True)),
    Column("finished", DateTime(timezone=True)),
    # one job of a repository at a time, waiting or running
    Index(
        "uq_jobs_active_repo", "repo", unique=True, sqlite_where=_ACTIVE, postgresql_where=_ACTIVE
    ),
    Index(None, "created"),
)
