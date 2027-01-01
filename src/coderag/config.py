import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class MissingSettingError(Exception):
    """Raised when a required setting is not configured."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    # API keys: optional until a command actually needs them.
    anthropic_api_key: SecretStr | None = None
    voyage_api_key: SecretStr | None = None

    # The repository that is scanned, indexed and asked about (REPO_PATH; the older name
    # FASTAPI_REPO_PATH still works). The default is the pinned target of the evaluation.
    repo_path: Path = Field(
        default=Path("data/repos/fastapi"),
        validation_alias=AliasChoices("repo_path", "fastapi_repo_path"),
    )
    # The folder of the local index and, for the repository it belongs to, of what is made from
    # that repository: manifests, symbol graph and caches. A path set on its own (QDRANT_PATH,
    # GRAPH_DB_PATH and the like) wins over it. Cost logs stay where their own settings say.
    index_dir: Path = Path("data/index")
    # Which registered repository is meant when none is named (`rag repo list`, S23). Unset, the
    # only registered one, else this.
    default_repo: str = "fastapi"
    # The id of the repository these settings are of; set by the registry, not by hand.
    repo_id: str | None = None
    # What is read of a repository (S26): `adapters`, the files a language adapter knows (Python and
    # Markdown); `all`, every text file, with its secrets masked. The registry keeps the choice of
    # each repository (`rag repo add --scope`); this is that of the one registered by itself.
    repo_scope: Literal["adapters", "all"] = "adapters"
    # The pinned version of the default repository.
    fastapi_tag: str = "0.143.0"
    fastapi_sha: str = "f5c6e9b4f9cadc1bf0f9a1fd672e621206b63007"

    # Scanner: files larger than this many bytes are excluded as TOO_LARGE.
    max_file_size_bytes: int = Field(default=500_000, gt=0)

    # Chunker: a chunk whose text is longer than this many UTF-8 bytes gets split.
    max_chunk_bytes: int = Field(default=4_000, gt=0)

    # The most a repository may be to be indexed (S24), checked before anything is sent: its
    # Python and documentation files, their bytes, and the embedding tokens of an index made from
    # nothing. The FastAPI repository has about 830 files, 4.6 MB and 1.1 million tokens.
    repo_max_files: int = Field(default=5_000, gt=0)
    repo_max_bytes: int = Field(default=20_000_000, gt=0)
    repo_max_tokens: int = Field(default=2_000_000, gt=0)

    # Embeddings (Voyage AI). The dimension is always sent, so it does not depend on the model's
    # default. The limits are those of an account without a payment method (3 requests and 10 000
    # tokens a minute, as the service states them); with one, raise them to 2 000 and 3 000 000.
    voyage_model: str = "voyage-4"
    embedding_dim: int = Field(default=1024, gt=0)
    voyage_requests_per_minute: int = Field(default=3, gt=0)
    voyage_tokens_per_minute: int = Field(default=10_000, gt=0)
    voyage_max_retries: int = Field(default=6, ge=0)

    # Vector index (Qdrant). Without a URL the index is a folder on disk (local mode, one process
    # at a time); setting QDRANT_URL, for example http://localhost:6333, switches to a server.
    qdrant_path: Path = Path("data/index/qdrant")
    qdrant_url: str | None = None
    # `chunks_hybrid` holds the dense and the sparse vector of every chunk (sprint 09); the
    # dense-only `chunks` of sprint 08 is what `rag migrate-sparse` copies it from.
    qdrant_collection: str = "chunks_hybrid"
    # The sections of the Markdown documentation, in a collection of their own, so they never
    # change how code is ranked (S23). Unset: QDRANT_COLLECTION with `_docs`.
    docs_collection: str = ""
    docs_manifest_path: Path = Path("data/index/manifest_docs.sqlite")
    # The sections of files that are neither code nor documentation (YAML, JSON, SQL, ...), in a
    # collection of their own for the same reason (S26). Unset: QDRANT_COLLECTION with `_sections`.
    sections_collection: str = ""
    sections_manifest_path: Path = Path("data/index/manifest_sections.sqlite")
    # What the index was made from, chunk by chunk (`rag index` compares with it, sprint 10).
    manifest_path: Path = Path("data/index/manifest.sqlite")
    # The index of the fixed-size chunks, which `rag ablation` compares with (sprint 18): a folder
    # of its own, so the main index is never written to.
    ablation_qdrant_path: Path = Path("data/index/qdrant_fixed")
    ablation_collection: str = "chunks_fixed"
    ablation_manifest_path: Path = Path("data/index/manifest_fixed.sqlite")

    # The query vectors of the evaluation (`rag eval --mode dense`), kept so a question is sent to
    # the embedding service once (sprint 11).
    query_cache_path: Path = Path("data/index/query_cache.sqlite")

    # Hybrid search: reciprocal rank fusion of the dense and the sparse channel (sprint 12). The
    # defaults are the setting `rag eval-sweep` chose (reports/hybrid-sweep.md): plain RRF is
    # k=60 with equal weights and test chunks as they are.
    rrf_k: int = Field(default=10, ge=0)
    rrf_dense_weight: float = Field(default=1.0, ge=0)
    rrf_sparse_weight: float = Field(default=0.75, ge=0)
    rrf_test_weight: float = Field(default=0.8, ge=0)  # multiplies the score of test chunks
    rrf_depth: int = Field(default=50, ge=1)  # results asked of each channel before fusing

    # Reranking (sprint 13): a model reads the question with each candidate of the hybrid search
    # and puts them in a better order. Off unless asked for, 50 candidates and the embedding text
    # of a chunk are what the golden set favoured (decisions M5 and M6 of notes/sprint-13.md).
    rerank_model: str = "rerank-3"
    rerank_enabled: bool = False  # `rag search` reranks without being asked
    rerank_candidates: int = Field(default=50, ge=1)  # how many fused results the reranker reads
    rerank_document: Literal["text", "embedding"] = "embedding"  # what it reads of a chunk
    # What the reranker said about a question and its candidates, so an evaluation sends each
    # call once.
    rerank_cache_path: Path = Path("data/index/rerank_cache.sqlite")
    # The most a rerank model takes a minute (Usage tier 1: rerank-3 2 000 requests and 2 000 000
    # tokens, the service's rate-limit page); the lower of this and the VOYAGE_* limits is used.
    rerank_requests_per_minute: int = Field(default=2_000, gt=0)
    rerank_tokens_per_minute: int = Field(default=2_000_000, gt=0)

    # The context for a question (sprint 14): the first search results, the chunks the symbol graph
    # adds to each, packed into a token budget.
    context_seed_results: int = Field(default=10, ge=1)  # results put in the context
    context_expand_per_result: int = Field(default=2, ge=0)  # chunks the graph adds per result
    context_token_budget: int = Field(default=8_000, gt=0)  # the most the pack may hold
    # After the results and what the graph adds, search results up to this place take the room the
    # budget has left; 0 or a value up to CONTEXT_SEED_RESULTS adds nothing. On by the rule of the
    # held-out evaluation of sprint 19 (reports/heldout.md).
    context_fill_results: int = Field(default=50, ge=0)
    # Which links the context follows in a repository with a front end. "chain" adds no neighbours
    # but follows the chain of the question, from the screen to the data, where the graph has calls
    # of a front end; elsewhere it is "names". The default by the rule of sprint 30 in
    # eval/README.md, until sprint 32 confirms it on the held-out set. The others add neighbours
    # (sprint 28): "names" follows calls tied by name alone, as before there was an adapter,
    # "resolved" what the adapter tied through imports, objects and hooks, "requests" the same
    # with functions that send a request and hooks first.
    context_links: Literal["names", "resolved", "requests", "chain"] = "chain"
    # Documentation in the context of a question (sprint 23): how it enters when the request does
    # not say (context/docs.py). "extra" (on top of the code) was chosen on the golden sets and
    # held the rule for answers in eval/README.md. The margin is that of "gate": how much nearer
    # to the question the documentation must be than the code (cosine).
    context_docs: Literal["off", "share", "gate", "extra"] = "extra"
    context_docs_margin: float = 0.0

    # Answers (sprint 15): Claude writes a cited answer from the packed context. Two tiers: the
    # small model for development (the default, cents for a whole sprint) and the model the final
    # measurements use (`rag ask --final`). Names and prices: notes/sprint-15.md.
    answer_model: str = "claude-haiku-5-5"
    answer_final_model: str = "claude-sonnet-5-6"
    answer_max_tokens: int = Field(default=2_000, gt=0)  # the most one answer may write
    answer_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    # Limits of one trace (`rag trace`). Each is checked before a request is sent; at a limit what
    # was found is the answer. `prompt` is the prompt of one request, `total` that of all requests
    # with their outputs; the cost counts the next request at its worst case.
    trace_max_steps: int = Field(default=10, ge=1)
    trace_max_prompt_tokens: int = Field(default=60_000, gt=0)
    trace_max_total_tokens: int = Field(default=350_000, gt=0)
    trace_max_seconds: float = Field(default=90.0, gt=0)
    trace_max_usd: float = Field(default=0.02, gt=0)
    trace_step_max_tokens: int = Field(default=4_000, gt=0)  # the most one reply may write
    trace_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    answer_cache_path: Path = Path("data/index/answer_cache.sqlite")  # answers already written
    # The cost logs of before sprint 22: they are read once into the database (`rag db upgrade`)
    # and no longer written.
    answer_log_path: Path = Path("data/index/answer_log.jsonl")
    judge_cache_path: Path = Path("data/index/judge_cache.sqlite")  # judgements already made
    judge_log_path: Path = Path("data/index/judge_log.jsonl")
    # A call that could take the money paid in a day or a month (UTC, read from the database) past
    # its limit is refused before it is sent. Asking (`rag ask`, the API) and evaluating are
    # counted apart (sprint 20). Raise one on purpose; 0 means nothing may be spent.
    answer_daily_limit_usd: float = Field(default=0.5, ge=0)
    answer_monthly_limit_usd: float = Field(default=5.0, ge=0)
    eval_daily_limit_usd: float = Field(default=1.0, ge=0)
    eval_monthly_limit_usd: float = Field(default=5.0, ge=0)

    # The HTTP service (sprint 16): `rag serve`. It listens on this machine only unless it is told
    # otherwise on the command line; no origin may call it from a browser unless listed here
    # (API_CORS_ORIGINS: comma separated, or a JSON list).
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65_535)
    api_cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # The most embedding tokens one `POST /index` may use; a plan that needs more is refused before
    # anything is sent (a full index of the FastAPI repository is about 900 000 tokens: build it
    # with `rag index`, which is a decision of the owner).
    api_index_max_tokens: int = Field(default=100_000, ge=0)
    # The API has no authentication, so what a stranger could do with it is off unless asked for
    # (sprint 20): `POST /index` changes the index and spends on embeddings, and a request may
    # not ask for more than the settings give (the final model, no answer cache, a longer answer
    # or a larger context).
    api_index_enabled: bool = False
    api_allow_costly_options: bool = False
    # The host names the service answers to (without port). A page that points a name of its own
    # at 127.0.0.1 is refused.
    api_allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["127.0.0.1", "localhost", "[::1]"]
    )

    @model_validator(mode="after")
    def _paths_under_index_dir(self) -> "Settings":
        for name, file in (
            ("qdrant_path", "qdrant"),
            ("manifest_path", "manifest.sqlite"),
            ("graph_db_path", "graph.sqlite"),
            ("docs_manifest_path", "manifest_docs.sqlite"),
            ("sections_manifest_path", "manifest_sections.sqlite"),
            ("query_cache_path", "query_cache.sqlite"),
            ("rerank_cache_path", "rerank_cache.sqlite"),
            ("answer_cache_path", "answer_cache.sqlite"),
            ("judge_cache_path", "judge_cache.sqlite"),
            ("ablation_qdrant_path", "qdrant_fixed"),
            ("ablation_manifest_path", "manifest_fixed.sqlite"),
        ):
            if name not in self.model_fields_set:
                setattr(self, name, self.index_dir / file)
        if not self.docs_collection:
            self.docs_collection = f"{self.qdrant_collection}_docs"
        if not self.sections_collection:
            self.sections_collection = f"{self.qdrant_collection}_sections"
        return self

    @property
    def project_name(self) -> str:
        """What the repository is called where a text names it (the judge's rubric)."""
        name = self.repo_path.resolve().name
        return "FastAPI" if name == "fastapi" else name

    @field_validator("api_cors_origins", "api_allowed_hosts", mode="before")
    @classmethod
    def _split_list(cls, value: object) -> object:
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    # The database of the repository registry, events and spending (sprint 22): PostgreSQL when
    # DATABASE_URL is set (postgresql://user:password@host:5432/name), else a SQLite file of its
    # own. It is one for every repository.
    database_url: SecretStr | None = None
    database_path: Path = Path("data/index/coderag.sqlite")

    # What the program writes about itself (sprint 22): `json` gives one JSON object per line.
    log_format: Literal["text", "json"] = "text"
    log_level: Literal["debug", "info", "warning", "error"] = "info"

    # Index jobs (S24): how many the worker runs at once (they share the rate limit of the
    # embedding service), and how long a job that failed for a reason that may pass waits before
    # its second attempt; the wait doubles with every further one.
    worker_concurrency: int = Field(default=3, ge=1, le=16)
    job_retry_seconds: float = Field(default=30.0, ge=0)

    # Symbol graph: the SQLite file `rag graph-build` writes and the graph commands read.
    graph_db_path: Path = Path("data/index/graph.sqlite")


def require(value: SecretStr | None, env_name: str) -> str:
    """Return the secret as plain text, or fail with a one-line message."""
    if value is None or not value.get_secret_value():
        raise MissingSettingError(f"{env_name} is not set; add it to .env")
    return value.get_secret_value()
