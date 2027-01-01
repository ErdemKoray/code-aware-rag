"""Request and response schemas of the HTTP API (S16)."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from coderag.chunking.model import ChunkKind
from coderag.context.chain import Layer
from coderag.context.docs import SourceChoice
from coderag.linking import Reason, Status, Through
from coderag.tracer.edges import Certainty
from coderag.tracer.loop import Ending
from coderag.tracer.loop import Status as TraceStatus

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


class CallCoverage(Response):
    """How many calls to an API have their endpoint in the repository."""

    calls: int = Field(description="Without wrappers and without the calls of tests.")
    matched: int = Field(description="Their endpoint is known.")
    ambiguous: int = Field(description="Several endpoints may answer, or one that is a guess.")
    unmatched: int
    reasons: dict[str, int] = Field(description="Why nothing answers: calls by reason.")
    wrappers: int = Field(
        description="Their path is a parameter: what calls the function around them is counted."
    )
    in_tests: int


class CallEndpoint(Response):
    method: str
    url: str = Field(description="The path it serves.")
    path: str = Field(description="The file it is declared in.")
    line: int


class ApiCallOut(Response):
    """A call to an API and what is known of its other end."""

    path: str = Field(description="The file it stands in.")
    line: int
    symbol: str
    is_test: bool
    method: str | None = Field(description="null when the code does not say it.")
    url: str | None = Field(description="The path it asks for; null when it is not known.")
    host: str | None
    status: Status
    reason: Reason | None = Field(
        description=(
            "Why nothing answers. `open`: the path is not known. `external`: another server. "
            "`no_endpoints`: no adapter reads the endpoints of this repository. `method`: the "
            "path is there for other methods. `missing`: no endpoint has the path."
        )
    )
    open: str | None = Field(description="Why the path is not known.")
    through: Through | None = Field(
        description=(
            "What brought the two paths together. `path`: they are the same. `proxy`: a proxy of "
            "the front end. `prefix`: a beginning that other calls need too."
        )
    )
    endpoints: list[CallEndpoint] = Field(
        description="What answers a matched call, or may answer an ambiguous one."
    )


class ApiCallList(BaseModel):
    id: str
    calls: list[ApiCallOut]


class CoverageResponse(BaseModel):
    """What became of every file of a repository at its last index run."""

    id: str
    files: int
    folders: int = Field(description="Left out as a whole; what is in them is not counted.")
    languages: list[CoverageLanguage]
    reasons: dict[str, int] = Field(description="Files and folders left out, by reason.")
    entries: list[CoverageFile] | None = Field(description="With `entries=true`: every file.")
    calls: CallCoverage | None = Field(
        description=(
            "Calls to an API; null while an index job runs, and without a graph that links them."
        )
    )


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


class Usage(Response):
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
    relation: str = Field(
        description="class, dependency, callee or caller; with CONTEXT_LINKS=chain the layer of "
        "the chain: screen, request, endpoint, service or data."
    )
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


class TraceRequest(Request):
    question: str = Field(min_length=1, max_length=4000)
    max_steps: int | None = Field(None, ge=1, description="Fewer requests than TRACE_MAX_STEPS.")
    max_usd: float | None = Field(None, gt=0, description="Less money than TRACE_MAX_USD.")


class TraceLimits(Response):
    """Each is checked before a request is sent."""

    steps: int = Field(description="Requests to the model.")
    prompt_tokens: int = Field(description="The prompt of one request.")
    total_tokens: int = Field(description="Prompts and outputs of all requests together.")
    seconds: float
    cost_usd: float = Field(description="Counts the next request at its worst case.")


class TraceStart(Response):
    """`event: start` of a trace."""

    id: str = Field(description="For `POST /repos/{repo_id}/traces/{id}/cancel`.")
    model: str
    question: str
    blocks: int
    files: int
    context_tokens: int
    limits: TraceLimits
    warning: str | None = Field(None, description=WARNING)


class TraceStep(Response):
    """`event: step`: one request to the model and the tools its reply used."""

    number: int
    calls: list[str] = Field(description="The names of the tools.")
    looked: list[str] = Field(description="What was looked for.")
    usage: Usage
    cost_usd: float
    seconds: float


class TraceLinkOut(Response):
    """`event: link`: a step of the chain. Links and `previous` are the nodes and the edges of a
    drawing; a chain can fork. A link that is corrected comes again with the same id and replaces
    the one before."""

    id: int = Field(
        description="From 1, in the order the links were found. The id of a withdrawn link is not "
        "used again."
    )
    layer: Layer
    path: str
    start_line: int
    end_line: int
    explanation: str
    previous: int | None = Field(description="The link it follows; null where a chain begins.")
    relation: str = Field(description="How it hangs together with that link, by the model.")
    certainty: Certainty | None = Field(
        description="Of the connection, by the program: `certain` is an edge that the code graph "
        "resolved, `possible` a candidate or a call known by its name only, `read` no edge: the "
        "model read it in the code. Null where a chain begins."
    )
    edge: str | None = Field(description="The edge of the code graph, when there is one.")
    rules: str = Field(
        "", description="What is checked, what stops the step, what is stored together."
    )


class TraceWithdrawn(BaseModel):
    """`event: withdrawn`: the model took a link back. The links that followed it come again."""

    id: int


class TraceMissing(Response):
    layer: Layer
    what: str
    looked: list[str] = Field(description="Where it was looked for, as the program recorded it.")


class TraceResult(BaseModel):
    """`event: result`: the whole chain, also of a trace that was cancelled or reached a limit."""

    question: str
    status: TraceStatus = Field(
        description="`complete`: the model finished, misses nothing and left no open point; "
        "`partial`; `not_found`."
    )
    ending: Ending = Field(description="`finished`, or what ended the trace before that.")
    summary: str
    links: list[TraceLinkOut]
    missing: list[TraceMissing]
    open: list[str] = Field(
        description="What the program knows of and the chain does not answer: code the graph leads "
        "to and nobody read, a link that follows nothing, a layer without a link."
    )
    refused: int = Field(description="Links that were not taken: their lines were not valid.")
    looked: list[str] = Field(description="Everything that was looked for.")
    text: str = Field(description="The answer as text, written from the links.")


class TraceDone(BaseModel):
    """`event: done`: the end of a trace that did not fail."""

    model: str
    steps: int
    tool_calls: int
    usage: Usage
    cost_usd: float
    paid_usd: float
    seconds: float
    spent_today_usd: float
    daily_limit_usd: float
    spent_month_usd: float
    monthly_limit_usd: float


class TraceCancelled(BaseModel):
    id: str
    cancel_requested: bool = True


class ErrorEvent(ErrorBody):
    """`event: error`: the end of a stream that failed after it had started."""
