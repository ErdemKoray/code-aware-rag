# The job queue

What the [index jobs](../docs/reference.md#index-jobs) of sprint 24 do, measured. Three kinds of
run, from the cheapest to the most real:

- **Script:** `uv run python scripts/measure_jobs.py`. No key and no network: a fake embedder that
  takes 1 s a call, SQLite, Qdrant in memory, made-up repositories of 301 chunks (6 calls each).
- **Smoke test:** `uv run python scripts/smoke.py`. The compose stack with a real PostgreSQL and
  Qdrant server, and a worker with the fake embedder.
- **Real embeddings:** the compose stack with `voyage-4` and three made-up repositories of 8 chunks
  each, run once by hand. 971 tokens in all.

## Three jobs side by side

| Run | One at a time | Three at a time |
|---|---:|---:|
| Script (two runs) | 19.0 and 19.2 s | 6.6 s |
| Real embeddings | not measured | all three started together; 5.0 s each |

The script shows what the queue can give when waiting for the service is what takes the time: nearly
three times as fast. **With the real service the jobs share one rate limit**, so the gain ends where
that limit is reached; on an account without a payment method (3 requests a minute) there is none.

## A worker that dies

| Run | Chunks | Stored before the death | Embedded by the second attempt | Embedded twice |
|---|---:|---:|---:|---:|
| Script (an exception nothing handles) | 301 | 128 | 173 | 0 |
| Smoke test (the container is killed) | 395 | 64 | 331 | 0 |

A test also kills a real worker process (`tests/test_worker.py`). What is stored after a group of 64
chunks is never embedded again; the group that was in hand is.

## A repository over a limit

| Run | Attempts | Calls to the embedder | Reason given |
|---|---:|---:|---|
| Script (`REPO_MAX_TOKENS=100`) | 1 | 0 | `repo_too_large` |
| Smoke test (`REPO_MAX_FILES=1`) | 1 | 0 | "25 files to index, more than the 1 allowed" |
| Real embeddings (`REPO_MAX_TOKENS=10`) | 1 | 0 | "about 307 embedding tokens, more than the 10 allowed", after 50 ms |

## With the real service

- **A wrong key** (`401`): the job failed at its first attempt after 1.1 s, the repository was
  marked incomplete and its searches carried the warning, and the web page showed the notice.
- **The same job with the right key** embedded only the one chunk that was new (43 tokens) and
  removed the mark.
- **The same search twice:** one request for the query vector (7 tokens), the same results in the
  same order.
