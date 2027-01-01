"""The FastAPI app (S16): routes over an `Engine`, errors as `{"code", "detail"}`."""

from importlib.metadata import version
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from coderag.api import schemas
from coderag.api.examples import find_example, load_examples
from coderag.api.page import WEB, PageFiles
from coderag.api.page import router as page_router
from coderag.api.sse import HEADERS, job_events, stream_events, trace_events
from coderag.coverage import LAYERS, FileCoverage, language_shown
from coderag.coverage import report as coverage_report
from coderag.graph.api_links import report_calls
from coderag.linking import Reason, Status
from coderag.observe.logs import RequestLog
from coderag.service.engine import AskOptions, Engine
from coderag.service.errors import ServiceError
from coderag.service.queue import Job
from coderag.service.stream import Failed

STATUS = {
    "invalid": 422,
    "not_allowed": 403,
    "not_found": 404,
    "no_results": 404,
    "no_index": 409,
    "no_graph": 409,
    "index_mismatch": 409,
    "index_busy": 409,
    "index_refused": 422,
    "indexing": 503,
    "index_locked": 503,
    "index_unavailable": 503,
    "ledger_unavailable": 503,
    "registry_unavailable": 503,
    "repo_too_large": 422,
    "worker_lost": 500,
    "not_configured": 503,
    "embedding_failed": 502,
    "generation_failed": 502,
    "spend_limit": 429,
    "internal": 500,
}
RETRY_AFTER = {"indexing": "10"}


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": schemas.ErrorBody, "description": "Error"} for code in codes}


def get_engine(request: Request) -> Engine:
    engine: Engine = request.app.state.engine
    return engine


EngineDep = Annotated[Engine, Depends(get_engine)]
router = APIRouter()  # what belongs to no repository
repo_router = APIRouter(prefix="/repos/{repo_id}")  # everything else names one

JOB_EVENTS: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "A server-sent event stream of `job` events (the fields of a job).",
        "content": {"text/event-stream": {"schema": {"type": "string"}}},
    },
    **_errors(404, 503),
}

SSE_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {
        "description": (
            "A server-sent event stream: `start`, `trace`, many `delta`, `sources`, `done`; or "
            "`error` in place of the last two when the answer fails after it started."
        ),
        "content": {
            "text/event-stream": {
                "schema": {"type": "string"},
                "example": (
                    'event: start\ndata: {"model":"claude-haiku-5-5","blocks":5,...}\n\n'
                    'event: trace\ndata: {"blocks":[...],"seeds":10,...}\n\n'
                    'event: delta\ndata: {"text":"The route is "}\n\n'
                    'event: sources\ndata: {"blocks":[...],"citations":[...],...}\n\n'
                    'event: done\ndata: {"status":"ANSWERED","paid_usd":0.0012,...}\n\n'
                ),
            }
        },
    },
    **_errors(403, 404, 409, 422, 429, 502, 503),
}


@repo_router.post("/query", responses=SSE_RESPONSE, response_class=StreamingResponse)
def query(repo_id: str, body: schemas.QueryRequest, engine: EngineDep) -> StreamingResponse:
    """Answer a question about the code, streamed as server-sent events.

    Failures before the first word (nothing found, no index, spend limit, a missing key) are
    ordinary HTTP errors; one after it is an `error` event.
    """
    chosen = engine.context_params(body.seeds, body.per_result, body.budget, body.expand, body.fill)
    stream = engine.ask(
        body.question,
        AskOptions(
            tier=body.tier,
            context=chosen,
            include_tests=body.include_tests,
            use_cache=body.use_cache,
            max_tokens=body.max_tokens,
            sources=body.sources,
        ),
        repo=repo_id,
    )
    failure = stream.prime()
    if isinstance(failure, Failed):
        raise failure.error
    return StreamingResponse(stream_events(stream), media_type="text/event-stream", headers=HEADERS)


TRACE_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {
        "description": (
            "A server-sent event stream: `start` (with the id of the trace), a `step` for every "
            "request to the model, a `link` for every link as soon as it is found (again when it "
            "is corrected), `withdrawn` for one that is taken back, `result`, `done`; "
            "or `error` in place of the last two."
        ),
        "content": {
            "text/event-stream": {
                "schema": {"type": "string"},
                "example": (
                    'event: start\ndata: {"id":"5f0c...","limits":{"steps":10,...},...}\n\n'
                    'event: link\ndata: {"id":1,"layer":"screen","path":"web/Login.tsx",...}\n\n'
                    'event: step\ndata: {"number":1,"calls":["add_link","links"],...}\n\n'
                    'event: result\ndata: {"status":"complete","links":[...],...}\n\n'
                    'event: done\ndata: {"steps":5,"cost_usd":0.0081,...}\n\n'
                ),
            }
        },
    },
    **_errors(403, 404, 409, 422, 502, 503),
}


@repo_router.post("/traces", responses=TRACE_RESPONSE, response_class=StreamingResponse)
def trace(repo_id: str, body: schemas.TraceRequest, engine: EngineDep) -> StreamingResponse:
    """Follow a flow from the front end to the data, link by link, streamed as server-sent events.

    The model starts from the context `/query` would use and looks for what is missing with
    read-only tools. Closing the connection stops it. Failures before the model is asked are
    ordinary HTTP errors; one after that is an `error` event.
    """
    limits = engine.trace_limits(body.max_steps, body.max_usd)
    stream = engine.trace(body.question, limits, repo=repo_id)
    failure = stream.prime()
    if failure is not None:
        raise failure.error
    return StreamingResponse(trace_events(stream), media_type="text/event-stream", headers=HEADERS)


@repo_router.post("/traces/{trace_id}/cancel", status_code=202, responses=_errors(404, 503))
def cancel_trace(repo_id: str, trace_id: str, engine: EngineDep) -> schemas.TraceCancelled:
    """Ask a running trace to stop. Its stream ends with `result` and `done`, with the links that
    were found until then. One that is over is not found."""
    engine.cancel_trace(trace_id, repo_id)
    return schemas.TraceCancelled(id=trace_id)


@repo_router.post("/search", responses=_errors(404, 409, 422, 502, 503))
def search(repo_id: str, body: schemas.SearchRequest, engine: EngineDep) -> schemas.SearchResponse:
    """The chunks that best match a query (dense, sparse or both fused)."""
    found = engine.search(
        body.query,
        limit=body.limit,
        mode=body.mode,
        kinds=body.kinds,
        include_tests=body.include_tests,
        repo=repo_id,
        sources=body.sources,
    )
    return schemas.SearchResponse(
        query=body.query,
        mode=body.mode,
        hits=[
            schemas.SearchHit(
                rank=rank,
                score=item.hit.score,
                path=item.hit.path,
                start_line=item.hit.start_line,
                end_line=item.hit.end_line,
                name=item.hit.qualified_name,
                kind=item.hit.kind,
                is_test=item.hit.is_test,
                dense_rank=item.dense_rank,
                sparse_rank=item.sparse_rank,
                text=item.hit.text if body.include_text else None,
            )
            for rank, item in enumerate(found, start=1)
        ],
        warning=engine.warning(repo_id),
    )


@repo_router.post("/context", responses=_errors(403, 404, 409, 422, 502, 503))
def context(
    repo_id: str, body: schemas.ContextRequest, engine: EngineDep
) -> schemas.ContextResponse:
    """The context pack `rag context` prints: search results and what the graph adds."""
    chosen = engine.context_params(body.seeds, body.per_result, body.budget, body.expand, body.fill)
    pack = engine.context(
        body.query,
        chosen,
        include_tests=body.include_tests,
        repo=repo_id,
        sources=body.sources,
    )
    return schemas.ContextResponse(
        query=body.query,
        text=pack.render(numbered=body.numbered),
        tokens=pack.tokens,
        budget=pack.budget,
        files=list(pack.files),
        blocks=[schemas.ContextBlock.model_validate(part) for part in pack.parts],
        warning=engine.warning(repo_id),
    )


@repo_router.get("/symbols/{name:path}", responses=_errors(404, 409, 503))
def symbols(
    repo_id: str, name: str, engine: EngineDep, limit: Annotated[int, Query(ge=1, le=500)] = 50
) -> schemas.SymbolResponse:
    """What the symbol graph says about a name: the data, and the text `rag symbol` prints."""
    found = engine.symbol(name, limit, repo=repo_id)
    return schemas.SymbolResponse(
        name=name,
        matches=[schemas.SymbolDetailsOut.model_validate(item) for item in found.matches],
        text=found.text,
    )


@repo_router.get("/code", responses=_errors(404, 409, 422, 503))
def code(
    repo_id: str,
    engine: EngineDep,
    path: Annotated[str, Query(min_length=1, max_length=500, description="As in a citation.")],
    start: Annotated[int, Query(ge=1)],
    end: Annotated[int, Query(ge=1)],
) -> schemas.CodeResponse:
    """Lines of an indexed file, to show what a citation points at.

    Only files of the index are read, by their exact path; anything else is `not_found`. A file
    that changed since it was indexed is refused (`index_mismatch`): its lines have moved.
    """
    return schemas.CodeResponse.model_validate(engine.code(path, start, end, repo=repo_id))


def _has_examples(repo_id: str, engine: Engine) -> bool:
    """Whether the recorded answers are about this repository. For the one they are about nothing
    is looked up, so they are shown with no index, registry or clone."""
    if load_examples()["source"]["repository"] == repo_id:
        return True
    engine.settings_of(repo_id)  # an unknown repository is not found
    return False


@repo_router.get("/examples", responses=_errors(404, 503))
def examples(repo_id: str, engine: EngineDep) -> schemas.ExampleList:
    """The example questions, whose answers are recorded: they need no key, index or budget.
    Another repository than the recorded one has none."""
    if not _has_examples(repo_id, engine):
        return schemas.ExampleList(source={}, examples=[])
    return schemas.ExampleList.model_validate(load_examples())


@repo_router.get("/examples/{slug}", responses=_errors(404, 503))
def example(repo_id: str, slug: str, engine: EngineDep) -> schemas.ExampleAnswer:
    """One recorded answer, with everything `/query` streamed when it was made."""
    found = find_example(slug) if _has_examples(repo_id, engine) else None
    if found is None:
        raise ServiceError("not_found", "no example by that name")
    return schemas.ExampleAnswer.model_validate(found)


def _job(job: Job) -> schemas.JobResponse:
    return schemas.JobResponse(
        id=job.id,
        repo=job.repo,
        state=job.state,
        options=job.options,
        created=job.created,
        started=job.started,
        finished=job.finished,
        phase=job.phase,
        done=job.done,
        total=job.total,
        tokens=job.tokens,
        attempts=job.attempts,
        cancel_requested=job.cancel_requested,
        result=job.result,
        error=schemas.ErrorBody(code=job.error_code, detail=job.error_detail or "")
        if job.error_code
        else None,
    )


@repo_router.post("/index", status_code=202, responses=_errors(403, 404, 409, 422, 503))
def start_index(repo_id: str, body: schemas.IndexRequest, engine: EngineDep) -> schemas.JobResponse:
    """Queue a job that brings the indexes to the state of the repository's source.

    Off unless API_INDEX_ENABLED is set. A repository has one job at a time; jobs of different
    repositories run side by side in the worker (with a local index, one at a time here). While a
    job writes a repository, its read endpoints answer 503. What a job may embed is capped by
    `API_INDEX_MAX_TOKENS`; a larger run is done with `rag index`.
    """
    job = engine.start_index(
        include_tests=body.include_tests,
        recreate=body.recreate,
        dry_run=body.dry_run,
        include_docs=body.docs,
        with_graph=body.graph,
        max_tokens=body.max_tokens,
        repo=repo_id,
    )
    return _job(job)


@repo_router.get("/index", responses=_errors(404, 503))
def latest_index_job(repo_id: str, engine: EngineDep) -> schemas.JobResponse:
    """The job of this repository that was queued last."""
    return _job(engine.latest_index_job(repo_id))


@repo_router.get("/index/{job_id}", responses=_errors(404, 503))
def index_job(repo_id: str, job_id: str, engine: EngineDep) -> schemas.JobResponse:
    """The state and progress of one job."""
    return _job(engine.index_job(job_id, repo_id))


@repo_router.post("/index/{job_id}/cancel", responses=_errors(403, 404, 503))
def cancel_index_job(repo_id: str, job_id: str, engine: EngineDep) -> schemas.JobResponse:
    """Ask a job to stop. One that waits is cancelled at once; a running one stops after the group
    of chunks in hand (`cancel_requested` until then). What was stored stays, and the repository
    says it is incomplete until a later job succeeds."""
    return _job(engine.cancel_index(job_id, repo_id))


@repo_router.get("/index/{job_id}/events", responses=JOB_EVENTS, response_class=StreamingResponse)
def index_job_events(repo_id: str, job_id: str, engine: EngineDep) -> StreamingResponse:
    """The job as it goes, as server-sent events: a `job` event when something changed, the last
    one when the job is over."""
    engine.index_job(job_id, repo_id)  # unknown is a 404, not a broken stream

    def read() -> schemas.JobResponse:
        return _job(engine.index_job(job_id, repo_id))

    return StreamingResponse(job_events(read), media_type="text/event-stream", headers=HEADERS)


@router.get("/health")
def health(engine: EngineDep) -> schemas.HealthResponse:
    """Whether the service is up and what it can do (never a key). What a repository has is said
    by `GET /repos/{repo_id}`."""
    return schemas.HealthResponse.model_validate(engine.health())


@router.get("/repos", responses=_errors(503))
def repositories(engine: EngineDep) -> schemas.RepoList:
    """The registered repositories (they are added and removed with `rag repo`)."""
    return schemas.RepoList(
        repositories=[
            schemas.RepoItem(id=repo.id, default=default) for repo, default in engine.repositories()
        ]
    )


@repo_router.get("", responses=_errors(404, 503))
def repository(repo_id: str, engine: EngineDep) -> schemas.RepoResponse:
    """What there is of one repository: its indexes, its graph and how its files were taken."""
    return schemas.RepoResponse.model_validate(engine.status(repo_id))


@repo_router.get("/coverage", responses=_errors(404, 503))
def coverage(
    repo_id: str,
    engine: EngineDep,
    entries: Annotated[bool, Query(description="Also list every file.")] = False,
    reason: Annotated[
        str | None, Query(max_length=32, description="List only what was left out for this.")
    ] = None,
) -> schemas.CoverageResponse:
    """What the repository holds, by language: what read the files, and why others were left out;
    and how many of its calls to an API have their endpoint. Before the first index run it is
    empty."""
    found = engine.coverage(repo_id)
    made = coverage_report(found)
    listed = [entry for entry in found if reason is None or entry.reason == reason]
    return schemas.CoverageResponse(
        id=repo_id,
        files=made.files,
        folders=made.folders,
        languages=[schemas.CoverageLanguage.model_validate(row) for row in made.languages],
        reasons=made.reasons,
        entries=[_coverage_file(entry) for entry in listed]
        if entries or reason is not None
        else None,
        calls=_call_coverage(engine, repo_id),
    )


def _call_coverage(engine: Engine, repo_id: str) -> schemas.CallCoverage | None:
    try:
        calls = engine.api_calls(repo_id)
    except ServiceError as error:
        if error.code in ("no_graph", "indexing"):  # the files are known all the same
            return None
        raise
    return schemas.CallCoverage.model_validate(report_calls(calls))


@repo_router.get("/coverage/calls", responses=_errors(404, 409, 503))
def api_calls(
    repo_id: str,
    engine: EngineDep,
    status: Annotated[Status | None, Query(description="Only calls with this status.")] = None,
    reason: Annotated[
        Reason | None, Query(description="Only calls without an endpoint for this.")
    ] = None,
) -> schemas.ApiCallList:
    """Every call to an API in the code, with the endpoints of this repository that answer it, or
    the reason why none does. Those of tests are in the list too."""
    return schemas.ApiCallList(
        id=repo_id,
        calls=[
            schemas.ApiCallOut.model_validate(call)
            for call in engine.api_calls(repo_id)
            if status in (None, call.status) and reason in (None, call.reason)
        ],
    )


def _coverage_file(entry: FileCoverage) -> schemas.CoverageFile:
    folder = entry.path.endswith("/")
    return schemas.CoverageFile(
        path=entry.path,
        layer=LAYERS[entry.tier],
        language=None if folder else language_shown(entry),
        reader=entry.adapter,
        reason=entry.reason,
        size_bytes=entry.size_bytes,
        chunks=entry.chunks,
        masked=entry.masked,
    )


def create_app(engine: Engine) -> FastAPI:
    """The app over an engine. The caller owns the engine and closes it."""
    app = FastAPI(
        title="Code-Aware RAG",
        version=version("coderag"),
        description="Questions about a Python code base, answered with citations.",
    )
    app.state.engine = engine
    origins = engine.settings.api_cors_origins
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
        )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=engine.settings.api_allowed_hosts)
    app.add_middleware(RequestLog)  # added last, so it sees every request and its final status

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, error: ServiceError) -> JSONResponse:
        headers = {"Retry-After": RETRY_AFTER[error.code]} if error.code in RETRY_AFTER else None
        return JSONResponse(
            {"code": error.code, "detail": error.detail},
            status_code=STATUS[error.code],
            headers=headers,
        )

    app.include_router(router)
    app.include_router(repo_router)
    app.include_router(page_router)
    app.mount("/static", PageFiles(directory=WEB), name="static")
    return app
