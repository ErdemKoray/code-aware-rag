"""Request and response schemas of the HTTP API (S16)."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from coderag.chunking.model import ChunkKind
from coderag.context.docs import SourceChoice

Mode = Literal["hybrid", "dense", "sparse"]
Tier = Literal["dev", "final"]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt option is an error, not ignored


class ContextOptions(Request):
    seeds: int | None = Field(
        None, ge=1, le=50, description="Search results used (default: CONTEXT_SEED_RESULTS)."
    )
    per_result: int | None = Field(
        None, ge=0, le=10, description="Chunks the graph adds per result (default: setting)."
    )
    budget: int | None = Field(
        None, ge=100, le=50_000, description="Token budget of the context (default: setting)."
    )
    expand: bool = Field(
        True, description="False: only the search results, nothing from the graph."
    )
    fill: int | None = Field(
        None,
        ge=0,
        le=50,
        description="Results up to this place fill the budget left (default: setting; 0: none).",
    )
    include_tests: bool = Field(True, description="False leaves the chunks of test files out.")
    sources: SourceChoice = Field(
        "auto",
        description="code, docs, all (both), sections (YAML, JSON, SQL and other files that are "
        "neither; only when asked for), or auto: what CONTEXT_DOCS says.",
    )


def _not_blank(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


class QueryRequest(ContextOptions):
    question: str = Field(min_length=1, max_length=4000)
    tier: Tier = Field("dev", description="dev: ANSWER_MODEL; final: ANSWER_FINAL_MODEL.")
    use_cache: bool = Field(True, description="False: do not read the answer cache.")
    max_tokens: int | None = Field(
        None, ge=1, le=16_000, description="The most the answer may write."
    )

    _strip = field_validator("question")(_not_blank)


class SearchRequest(Request):
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(10, ge=1, le=50)
    mode: Mode = "hybrid"
    kinds: list[ChunkKind] | None = Field(
        None, max_length=len(ChunkKind), description="Only these kinds."
    )
    include_tests: bool = True
    include_text: bool = Field(False, description="Put the text of each chunk in the result.")
    sources: SourceChoice = Field(
        "auto",
        description="code (also auto), docs, all (both, one result of each in turn), or sections: "
        "YAML, JSON, SQL and other files that are neither.",
    )

    _strip = field_validator("query")(_not_blank)


class ContextRequest(ContextOptions):
    query: str = Field(min_length=1, max_length=4000)
    numbered: bool = Field(True, description="Write line numbers, as the model gets the context.")

    _strip = field_validator("query")(_not_blank)


class IndexRequest(Request):
    include_tests: bool = True
    recreate: bool = Field(False, description="Drop the collection first (after a model change).")
    dry_run: bool = Field(False, description="Plan only: send, write and change nothing.")
    graph: bool = Field(True, description="Bring the symbol graph up to date as well.")
    docs: bool = Field(True, description="Bring the documentation index up to date as well.")
    max_tokens: int | None = Field(
        None, ge=1, description="Refuse a run that embeds more (capped by API_INDEX_MAX_TOKENS)."
    )


# --- responses -------------------------------------------------------------------------------


class Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SearchHit(Response):
    rank: int
    score: float
    path: str
    start_line: int
    end_line: int
    name: str | None
    kind: str
    is_test: bool
    dense_rank: int | None
    sparse_rank: int | None
    text: str | None = None


WARNING = "Set when an index run did not finish: results may miss part of the repository."


class SearchResponse(Response):
    query: str
    mode: Mode
    hits: list[SearchHit]
    warning: str | None = Field(None, description=WARNING)


class ContextBlock(Response):
    path: str
    start_line: int
    end_line: int
    names: list[str]
    reasons: list[str]
    score: float


class ContextResponse(Response):
    query: str
    text: str
    tokens: int
    warning: str | None = Field(None, description=WARNING)
    budget: int
    files: list[str]
    blocks: list[ContextBlock]


class SourceBlock(ContextBlock):
    cited: bool = Field(description="A valid citation of the answer falls inside this block.")


class Citation(Response):
    text: str
    path: str
    start_line: int
    end_line: int
    valid: bool
    reason: str = Field(description="Why it is not valid; empty when it is.")


class CodeResponse(Response):
    path: str
    start_line: int
    end_line: int = Field(description="The last line given; the file may end before the request.")
    line_count: int = Field(description="Lines of the whole file.")
    lines: list[str]
    inside: str | None = Field(
        description="The quotes of the string (a docstring) that the first line is inside of."
    )


class LinkOut(Response):
    resolution: str
    target: str | None
    location: str | None
    external: str | None
    text: str


class BaseOut(Response):
    base: str
    link: LinkOut


class RouteOut(Response):
    method: str
    path: str
    handler: str | None
    line: int
    own: bool


class DependencyOut(Response):
    kind: str
    via: str
    target: str | None
    line: int
    link: LinkOut


class SymbolOut(Response):
    path: str
    qualname: str
    name: str
    kind: str
    start_line: int
    end_line: int
    signature: str | None
    docstring: str | None
    decorators: list[str]
    is_test: bool


class SymbolDetailsOut(Response):
    symbol: SymbolOut
    bases: list[BaseOut]
    subclasses: list[SymbolOut]
    routes: list[RouteOut]
    dependencies: list[DependencyOut]
    stands_for: list[DependencyOut]
    callee_count: int
    caller_count: int


class SymbolResponse(Response):
    name: str
    matches: list[SymbolDetailsOut]
    text: str = Field(description="What `rag symbol` prints for the same name.")


class HealthResponse(Response):
    status: Literal["ok", "indexing", "degraded"]
    indexing: bool
    voyage_configured: bool
    anthropic_configured: bool
    embedding_model: str
    answer_model: str
    answer_final_model: str
    spent_today_usd: float | None
    daily_limit_usd: float
    spent_month_usd: float | None
    monthly_limit_usd: float
    database: bool
    qdrant: Literal["local", "server"]


class RepoItem(Response):
    id: str
    default: bool = Field(description="The one that is meant when none is chosen.")


class RepoList(Response):
    repositories: list[RepoItem]


class RepoResponse(Response):
    id: str
    indexing: bool
    index_exists: bool
    points: int | None = Field(description="Chunks of code; null while an index job runs.")
    docs_points: int | None = Field(description="Sections of documentation; null as above.")
    sections_points: int | None = Field(
        description="Sections of files that are neither code nor documentation; null as above."
    )
    scope: str = Field(description="What is read: `adapters` or `all` text files.")
    graph_exists: bool
    files: dict[str, int] = Field(
        description="Files by how they were taken: code, documentation, or why they were not."
    )
    warning: str | None = Field(None, description=WARNING)


class CoverageLanguage(Response):
    """The files of one language, by what read them."""

    language: str
    files: int
    adapter: int = Field(description="Read by an adapter that knows the language.")
    basic: int = Field(description="Cut at their definitions by rules many languages share.")
    sections: int = Field(description="Read as sections, not as code.")
    excluded: int
    chunks: int
    masked: int = Field(description="Secrets taken out of them.")


class CoverageFile(BaseModel):
    path: str = Field(description="A folder that was left out as a whole ends with `/`.")
    layer: Literal["adapter", "basic", "sections", "excluded"]
    language: str | None
    reader: str | None
    reason: str | None = Field(description="Why it was left out.")
    size_bytes: int | None
    chunks: int
    masked: int


class CoverageResponse(BaseModel):
    """What became of every file of a repository at its last index run."""

    id: str
    files: int
    folders: int = Field(description="Left out as a whole; what is in them is not counted.")
    languages: list[CoverageLanguage]
    reasons: dict[str, int] = Field(description="Files and folders left out, by reason.")
    entries: list[CoverageFile] | None = Field(description="With `entries=true`: every file.")


class JobResponse(BaseModel):
    """An index job: queued, then running, then succeeded, failed or cancelled."""

    id: str
    repo: str
    state: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    options: dict[str, Any]
    created: float
    started: float | None
    finished: float | None
    phase: str | None = Field(description="Of a running job: reading, code, docs or sections.")
    done: int = Field(description="Chunks in the index so far, of `total`.")
    total: int
    tokens: int = Field(description="Embedding tokens used, over all attempts.")
    attempts: int
    cancel_requested: bool
    result: dict[str, Any] | None
    error: "ErrorBody | None" = Field(
        description="Why it failed; of a queued job, why its last attempt did."
    )


class ErrorBody(BaseModel):
    code: str
    detail: str


JobResponse.model_rebuild()


# --- the events of POST /query ---------------------------------------------------------------


class Usage(BaseModel):
    input_tokens: int
    output_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int


class StartEvent(BaseModel):
    """`event: start`: what the answer is made from."""

    model: str
    question: str
    blocks: int
    files: int
    context_tokens: int
    warning: str | None = Field(None, description=WARNING)


class TraceLink(Response):
    relation: str = Field(description="class, dependency, callee or caller.")
    of: str = Field(description="The symbol of the search result, `path::qualified.name`.")
    result: int = Field(description="The place of that search result.")


class TraceBlock(Response):
    path: str
    start_line: int
    end_line: int
    names: list[str]
    origin: Literal["search", "graph", "fill", "docs"] = Field(
        description="A first search result, added by the symbol graph, a further result, or a "
        "section of the documentation."
    )
    result: int | None = Field(description="Its best place in the search; null: only the graph.")
    dense_rank: int | None
    sparse_rank: int | None
    links: list[TraceLink]
    pieces: list[int] = Field(description="Its chunks, as places in the list of all chunks.")


class TraceEvent(Response):
    """`event: trace`: how the context was found, block by block, in the order it was sent."""

    blocks: list[TraceBlock]
    seeds: int
    tokens: int
    budget: int
    left_out: int
    pieces: int = Field(description="Chunks in the index; 0 when not known.")
    source_pieces: int = Field(description="Those outside the tests; they come first.")


class DeltaEvent(BaseModel):
    """`event: delta`: a piece of the answer, in order. Joined they are the answer text."""

    text: str


class SourcesEvent(BaseModel):
    """`event: sources`: the blocks the answer was written from and the check of its citations."""

    blocks: list[SourceBlock]
    citations: list[Citation]
    invalid_citations: int
    uncited: bool


class DoneEvent(BaseModel):
    """`event: done`: the end of a good stream."""

    status: str = Field(description="ANSWERED, NOT_FOUND or UNKNOWN.")
    model: str
    from_cache: bool
    stop_reason: str
    usage: Usage
    cost_usd: float | None
    paid_usd: float
    seconds: float
    spent_today_usd: float
    daily_limit_usd: float
    spent_month_usd: float
    monthly_limit_usd: float


class RecordedDone(BaseModel):
    """`done` of a recorded answer: without what it said about the service at that time."""

    status: str
    model: str
    stop_reason: str
    usage: Usage
    cost_usd: float | None
    seconds: float


class ExampleLink(BaseModel):
    slug: str
    label: str
    type: str = Field(description="Its kind in the golden set.")
    question: str


class ExampleList(BaseModel):
    source: dict[str, str] = Field(description="What the recorded answers were made from.")
    examples: list[ExampleLink]


class ExampleAnswer(ExampleLink):
    """A recorded answer: the events of `/query`, by name, with the text in one piece."""

    start: StartEvent
    trace: TraceEvent
    text: str
    sources: SourcesEvent
    done: RecordedDone


class ErrorEvent(ErrorBody):
    """`event: error`: the end of a stream that failed after it had started."""
