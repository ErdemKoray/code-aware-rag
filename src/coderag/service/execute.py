"""Run one job of the queue (S24): what `rag worker` does, and the service itself when the index
is a local folder.

The holder keeps the lease by a heartbeat while the job runs. Between the groups of chunks it
looks whether the job is to be cancelled, whether the process is stopping and whether the job is
still its own. A group that was stored stays stored, so another attempt embeds only what is
missing.

A failure that may pass (the network, a 429, a 5xx, a database or index server that is away) puts
the job back to be tried again after a wait that doubles; anything else, and the last attempt,
ends it as failed with the reason.
"""

import logging
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from typing import Any

import httpx
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from sqlalchemy.exc import OperationalError

from coderag.config import MissingSettingError, Settings
from coderag.embed.base import Embedder, EmbeddingError
from coderag.index.manifest import ManifestError
from coderag.index.store import IndexMismatchError
from coderag.repos import Registry, RegistryUnavailable, RepoError, UnknownRepo, settings_for
from coderag.service.errors import ServiceError
from coderag.service.indexing import DryRun, IndexOutcome, IndexRefused, RepoTooLarge
from coderag.service.queue import HEARTBEAT_SECONDS, Job, Lost, Queue
from coderag.service.repository import (
    RepositoryOutcome,
    RepositoryPlan,
    Sources,
    index_repository,
    plan_repository,
    read_sources,
)

log = logging.getLogger(__name__)

EmbedderFactory = Callable[[Settings], Embedder]
ClientFactory = Callable[[Settings], QdrantClient]
# What holds the index while a job reads or writes it; the argument says that it writes. A worker
# needs none: its Qdrant server takes reads meanwhile.
Holding = Callable[[bool], AbstractContextManager[Any]]


class Cancelled(Exception):
    """The job was asked to stop."""


class Stopping(Exception):
    """The process that runs the job is stopping."""


def _nothing(writes: bool) -> AbstractContextManager[None]:
    return nullcontext()


def is_transient(error: BaseException) -> bool:
    """Whether the cause of a failure may pass by itself."""
    if isinstance(error, EmbeddingError):
        return error.transient
    if isinstance(error, UnexpectedResponse):
        return error.status_code == 429 or (error.status_code or 0) >= 500
    return isinstance(
        error,
        (
            httpx.TransportError,
            ResponseHandlingException,
            OperationalError,
            RegistryUnavailable,
            ConnectionError,
        ),
    )


def reason_of(error: BaseException) -> tuple[str, str]:
    """The code and the sentence a failed job says. Of an unexpected failure only its type is
    said: its message may quote a file or an address."""
    if isinstance(error, ServiceError):
        return error.code, error.detail
    if isinstance(error, RepoTooLarge):
        return "repo_too_large", str(error)
    if isinstance(error, IndexRefused):
        return "index_refused", str(error)
    if isinstance(error, (ManifestError, IndexMismatchError)):
        return "index_mismatch", str(error)
    if isinstance(error, EmbeddingError):
        return "embedding_failed", f"{error}; what was embedded is stored, run the job again"
    if isinstance(error, MissingSettingError):
        return "not_configured", str(error)
    if isinstance(error, UnknownRepo):
        return "not_found", str(error)
    if isinstance(error, RegistryUnavailable):
        return "registry_unavailable", str(error)
    if isinstance(error, RepoError):
        return "invalid", str(error)
    if isinstance(error, (ResponseHandlingException, UnexpectedResponse)):
        return "index_unavailable", "the index server did not take a request"
    if isinstance(error, NotADirectoryError):
        return "invalid", "the repository folder is not there"
    return "internal", type(error).__name__


def run_job(
    queue: Queue,
    job: Job,
    settings: Settings,
    *,
    embedder_factory: EmbedderFactory,
    client_factory: ClientFactory,
    owns_client: bool = True,
    holding: Holding = _nothing,
    stop: threading.Event | None = None,
    retry_seconds: float | None = None,
    heartbeat: float = HEARTBEAT_SECONDS,
) -> None:
    """Run a job that `queue.claim` gave and write how it ended."""
    wait = settings.job_retry_seconds if retry_seconds is None else retry_seconds
    fields = {"job": job.id, "repo": job.repo, "attempt": job.attempts}
    log.info("job started", extra={"fields": fields})
    done = threading.Event()

    def beat() -> None:
        while not done.wait(heartbeat):
            try:
                queue.keep(job)
            except Lost:
                return
            except Exception as error:  # a database that is away for a moment: try again
                log.warning("the heartbeat of a job failed (%s)", type(error).__name__)

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    ended = "failed"
    try:
        result = _work(
            queue, job, settings, embedder_factory, client_factory, owns_client, holding, stop
        )
    except Cancelled:
        queue.finish(job, "cancelled")
        ended = "cancelled"
    except Stopping:
        queue.release(job)
        ended = "released"
    except Lost:
        ended = "lost"
    except Exception as error:
        code, detail = reason_of(error)
        if code == "internal":
            log.exception("the index job failed")
        if is_transient(error) and job.attempts < queue.max_attempts:
            queue.retry(job, wait * 2 ** (job.attempts - 1), code, detail)
            ended = "to be tried again"
        else:
            if is_transient(error):
                detail = f"{detail} (tried {job.attempts} times)"
            queue.finish(job, "failed", code=code, detail=detail)
    else:
        queue.finish(job, "succeeded", result=result)
        ended = "succeeded"
    finally:
        done.set()
        thread.join(timeout=5)
    log.info("job %s", ended, extra={"fields": fields})


def _settings_of(settings: Settings, repo: str) -> Settings:
    if not repo:
        return settings
    return settings_for(settings, Registry.from_settings(settings).get(repo))


def _work(
    queue: Queue,
    job: Job,
    base: Settings,
    embedder_factory: EmbedderFactory,
    client_factory: ClientFactory,
    owns_client: bool,
    holding: Holding,
    stop: threading.Event | None,
) -> dict[str, Any]:
    options = job.options

    def check(**values: Any) -> None:
        """Keep the job, write what is given, and stop when asked to."""
        if stop is not None and stop.is_set():
            raise Stopping
        if queue.keep(job, **values).cancel_requested:
            raise Cancelled

    check(phase="reading", done=0, total=0)
    settings = _settings_of(base, job.repo)
    if not settings.repo_path.is_dir():
        raise NotADirectoryError
    sources = read_sources(
        settings,
        include_tests=options.get("include_tests", True),
        include_docs=options.get("docs", True),
    )
    check()
    recreate = options.get("recreate", False)
    client = client_factory(settings)
    try:
        if options.get("dry_run"):
            with holding(False):
                planned = plan_repository(settings, sources, client, recreate=recreate)
            return plan_summary(sources, planned)
        embedder = embedder_factory(settings)
        before = embedder.stats.tokens

        def progress(done: int, total: int) -> None:
            check(
                phase=phase_of(sources, done),
                done=done,
                total=total,
                tokens=job.tokens + embedder.stats.tokens - before,
            )

        with holding(True):
            outcome = index_repository(
                settings,
                sources,
                embedder,
                client,
                recreate=recreate,
                recreated=job.recreated,
                with_graph=options.get("graph", True),
                max_tokens=options.get("max_tokens"),
                allow_removal=options.get("allow_removal", False),
                on_progress=progress,
                before_write=check,
                on_recreated=lambda collection: queue.recreated(job, collection),
            )
        return run_summary(outcome)
    finally:
        if owns_client:
            client.close()


def phase_of(sources: Sources, done: int) -> str:
    if done <= len(sources.code):
        return "code"
    return "docs" if done <= len(sources.code) + len(sources.documents) else "sections"


def _planned(part: DryRun | None, files: int) -> dict[str, Any] | None:
    if part is None:
        return None
    plan = part.plan
    return {
        "files": files,
        "sections": part.chunks,
        "to_add": plan.added,
        "to_update": plan.updated,
        "to_delete": plan.deleted,
        "unchanged": plan.unchanged,
        "to_embed": len(plan.embed),
        "estimated_tokens": plan.estimated_tokens,
    }


def _made(part: IndexOutcome | None) -> dict[str, Any] | None:
    if part is None:
        return None
    return {
        "files": part.files,
        "sections": part.chunks,
        "embedded": part.result.embedded,
        "removed": part.result.deleted,
        "points_stored": part.result.stored,
        "tokens": part.result.tokens,
    }


def plan_summary(sources: Sources, planned: RepositoryPlan) -> dict[str, Any]:
    """The counts of a dry run."""
    report = planned.code
    plan = report.plan
    return {
        "dry_run": True,
        "files": report.files,
        "chunks": report.chunks,
        "files_added": plan.files_added,
        "files_changed": plan.files_changed,
        "files_deleted": plan.files_deleted,
        "to_add": plan.added,
        "to_update": plan.updated,
        "to_move": len(plan.moved),
        "to_delete": plan.deleted,
        "unchanged": plan.unchanged,
        "to_embed": len(plan.embed),
        "estimated_tokens": planned.estimated_tokens,  # of everything
        "graph": report.graph.status if report.graph is not None else None,
        "documents": _planned(planned.documents, sources.document_files),
        "other_files": _planned(planned.sections, sources.section_files),
    }


def run_summary(made: RepositoryOutcome) -> dict[str, Any]:
    """The counts of a run (of its last attempt: what an earlier one stored counts as stored)."""
    outcome = made.code
    result = outcome.result
    return {
        "dry_run": False,
        "files": outcome.files,
        "chunks": outcome.chunks,
        "already_stored": result.already_done,
        "embedded": result.embedded,
        "added": result.added,
        "updated": result.updated,
        "moved": result.moved,
        "removed": result.deleted,
        "points_stored": result.stored,
        "tokens": result.tokens,
        "requests": result.requests,
        "seconds": round(result.elapsed_seconds, 2),
        "graph": outcome.graph.status if outcome.graph is not None else None,
        "documents": _made(made.documents),
        "other_files": _made(made.sections),
    }
