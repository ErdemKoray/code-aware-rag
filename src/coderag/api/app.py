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
from coderag.api.sse import HEADERS, stream_events
from coderag.observe.logs import RequestLog
from coderag.service.engine import AskOptions, Engine
from coderag.service.errors import ServiceError
from coderag.service.jobs import Job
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
router = APIRouter()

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


@router.post("/query", responses=SSE_RESPONSE, response_class=StreamingResponse)
def query(body: schemas.QueryRequest, engine: EngineDep) -> StreamingResponse:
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
        ),
    )
    failure = stream.prime()
    if isinstance(failure, Failed):
        raise failure.error
    return StreamingResponse(stream_events(stream), media_type="text/event-stream", headers=HEADERS)


@router.post("/search", responses=_errors(409, 422, 502, 503))
def search(body: schemas.SearchRequest, engine: EngineDep) -> schemas.SearchResponse:
    """The chunks that best match a query (dense, sparse or both fused)."""
    found = engine.search(
        body.query,
        limit=body.limit,
        mode=body.mode,
        kinds=body.kinds,
        include_tests=body.include_tests,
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
    )


@router.post("/context", responses=_errors(403, 404, 409, 422, 502, 503))
def context(body: schemas.ContextRequest, engine: EngineDep) -> schemas.ContextResponse:
    """The context pack `rag context` prints: search results and what the graph adds."""
    chosen = engine.context_params(body.seeds, body.per_result, body.budget, body.expand, body.fill)
    pack = engine.context(body.query, chosen, include_tests=body.include_tests)
    return schemas.ContextResponse(
        query=body.query,
        text=pack.render(numbered=body.numbered),
        tokens=pack.tokens,
        budget=pack.budget,
        files=list(pack.files),
        blocks=[schemas.ContextBlock.model_validate(part) for part in pack.parts],
    )


@router.get("/symbols/{name:path}", responses=_errors(404, 409, 503))
def symbols(
    name: str, engine: EngineDep, limit: Annotated[int, Query(ge=1, le=500)] = 50
) -> schemas.SymbolResponse:
    """What the symbol graph says about a name: the data, and the text `rag symbol` prints."""
    found = engine.symbol(name, limit)
    return schemas.SymbolResponse(
        name=name,
        matches=[schemas.SymbolDetailsOut.model_validate(item) for item in found.matches],
        text=found.text,
    )


@router.get("/code", responses=_errors(404, 409, 422, 503))
def code(
    engine: EngineDep,
    path: Annotated[str, Query(min_length=1, max_length=500, description="As in a citation.")],
    start: Annotated[int, Query(ge=1)],
    end: Annotated[int, Query(ge=1)],
) -> schemas.CodeResponse:
    """Lines of an indexed file, to show what a citation points at.

    Only files of the index are read, by their exact path; anything else is `not_found`. A file
    that changed since it was indexed is refused (`index_mismatch`): its lines have moved.
    """
    return schemas.CodeResponse.model_validate(engine.code(path, start, end))


@router.get("/examples")
def examples() -> schemas.ExampleList:
    """The example questions, whose answers are recorded: they need no key, index or budget."""
    return schemas.ExampleList.model_validate(load_examples())


@router.get("/examples/{slug}", responses=_errors(404))
def example(slug: str) -> schemas.ExampleAnswer:
    """One recorded answer, with everything `/query` streamed when it was made."""
    found = find_example(slug)
    if found is None:
        raise ServiceError("not_found", "no example by that name")
    return schemas.ExampleAnswer.model_validate(found)


def _job(job: Job) -> schemas.JobResponse:
    return schemas.JobResponse(
        id=job.id,
        state=job.state,
        options=job.options,
        created=job.created,
        finished=job.finished,
        done=job.done,
        total=job.total,
        result=job.result,
        error=schemas.ErrorBody(code=job.error.code, detail=job.error.detail)
        if job.error
        else None,
    )


@router.post("/index", status_code=202, responses=_errors(403, 409, 422, 503))
def start_index(body: schemas.IndexRequest, engine: EngineDep) -> schemas.JobResponse:
    """Start a background job that brings the index to the state of the configured repository.

    Off unless API_INDEX_ENABLED is set. One job runs at a time. While one writes the index, the
    read endpoints answer 503. What a job may embed is capped by `API_INDEX_MAX_TOKENS`; a
    larger run is done with `rag index`.
    """
    job = engine.start_index(
        include_tests=body.include_tests,
        recreate=body.recreate,
        dry_run=body.dry_run,
        with_graph=body.graph,
        max_tokens=body.max_tokens,
    )
    return _job(job)


@router.get("/index", responses=_errors(404))
def latest_index_job(engine: EngineDep) -> schemas.JobResponse:
    """The job that was started last."""
    job = engine.jobs.latest()
    if job is None:
        raise ServiceError("not_found", "no index job has been started")
    return _job(job)


@router.get("/index/{job_id}", responses=_errors(404))
def index_job(job_id: str, engine: EngineDep) -> schemas.JobResponse:
    """The state and progress of one job (jobs are kept in memory, the last 20)."""
    job = engine.jobs.get(job_id)
    if job is None:
        raise ServiceError("not_found", f"no index job {job_id!r}")
    return _job(job)


@router.get("/health")
def health(engine: EngineDep) -> schemas.HealthResponse:
    """Whether the service is up, what it has, and what it can do (never a key)."""
    return schemas.HealthResponse.model_validate(engine.health())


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
    app.include_router(page_router)
    app.mount("/static", PageFiles(directory=WEB), name="static")
    return app
