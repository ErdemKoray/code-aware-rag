"""What can go wrong in the service, as codes a client can act on (S16).

The service layer raises `ServiceError`; the HTTP layer turns the code into a status. The detail
is a sentence for a person and never holds a key or a path outside the repository.
"""

from dataclasses import dataclass

# code -> what it means
CODES = {
    "invalid": "the request cannot be served as asked",
    "not_allowed": "the service is not set up to allow this",
    "not_found": "nothing by that name",
    "no_results": "the search found nothing to answer from",
    "no_index": "there is no index yet (run an index job first)",
    "no_graph": "there is no symbol graph yet (run an index job first)",
    "index_mismatch": "the index was made for another embedding model or size",
    "indexing": "an index job is running; the service answers again when it is done",
    "index_busy": "an index job is already running",
    "index_refused": "the index job is larger than the service allows",
    "repo_too_large": "the repository is larger than the limits allow",
    "worker_lost": "the process that ran the job stopped",
    "registry_unavailable": "the database of the repositories cannot be reached",
    "index_locked": "the index is in use by another process",
    "not_configured": "a key the request needs is not set",
    "embedding_failed": "the embedding service failed",
    "generation_failed": "the language model failed",
    "spend_limit": "the answer spending limit would be passed",
    "index_unavailable": "the index server cannot be reached",
    "ledger_unavailable": "the database of the spend limits cannot be used",
    "internal": "something unexpected failed",
}


@dataclass
class ServiceError(Exception):
    code: str
    detail: str

    def __post_init__(self) -> None:
        if self.code not in CODES:
            raise ValueError(f"unknown service error code {self.code!r}")
        super().__init__(f"{self.code}: {self.detail}")
