# Code-Aware RAG

[![CI](https://github.com/ErdemKoray/code-aware-rag/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ErdemKoray/code-aware-rag/actions/workflows/ci.yml)

A retrieval-augmented generation system that answers questions about a Python codebase with precise `file:line` citations.

> **Status:** Early development. The index half works: the structure-aware chunker (phase 1, [report](reports/phase1.md)), the SQLite symbol graph ([report](reports/graph.md)), Voyage embeddings ([report](reports/embedding.md)), and a local Qdrant index of the pinned FastAPI clone with a dense and a sparse (word) vector per chunk ([report](reports/indexing.md)). Dense and sparse search can each be run on their own, and `rag search` fuses them by default (reciprocal rank fusion, settings chosen by a sweep, [report](reports/hybrid-sweep.md)); all three are measured against a golden set of 50 questions (`rag eval`, runs in [reports/eval](reports/eval)). A reranking model (Voyage `rerank-3`) can reorder the best hybrid results (`--rerank`); it is off by default. `rag index` is incremental: a second run embeds nothing, an edit costs the chunks it touches, and deleted code leaves the vector index and the symbol graph. Search results are expanded with the symbol graph, packed into a token budget and answered with citations (`rag ask`, `rag serve`); an [ablation](reports/ablation.md) compares this pipeline with fixed-size chunks. On 25 questions that no setting was chosen on ([held-out evaluation](reports/heldout.md)), filling the context's token budget with further search results raised answer correctness from 3.98 to 4.30 (of 5), so it is now the default.

## Why

Classic RAG splits documents into fixed-size chunks. On source code this breaks functions in half, separates methods from their classes, and loses the relationships between symbols. Questions like *"which dependencies does this endpoint use?"* or *"where is the OAuth2 password flow defined?"* end up answered from fragments.

Code-Aware RAG splits code along its real structure instead: functions, classes, methods and module-level blocks, parsed from the syntax tree. It also stores how symbols relate to each other (calls, imports, inheritance), so answers can follow the code the way a developer would.

## How it works (planned)

```
Repository ──► Scanner ──► Parser (tree-sitter) ──► Chunker
                                                      │
                     ┌────────────────────────────────┤
                     ▼                                ▼
          Symbol graph (SQLite)          Dense + sparse vectors (Qdrant)

Question ──► Hybrid search ──► Rerank ──► Graph expansion
         ──► Context packing ──► LLM answer with file:line citations
```

- **Structure-aware chunking:** each chunk is a complete logical unit with its signature, docstring, decorators and parent class.
- **Hybrid search:** semantic search combined with exact identifier matching, so names like `OAuth2PasswordBearer` are never lost.
- **Symbol graph:** callers, callees and parent classes are pulled in when they help answer the question.
- **Grounded answers:** every claim cites a file and line range; if the context does not contain the answer, the system says so.
- **Measured, not assumed:** a hand-built question set and ablation studies compare this approach against fixed-size chunking.

## Tech stack

| Layer | Choice |
|---|---|
| Language & tooling | Python 3.12+, uv, ruff, pytest |
| Parsing | tree-sitter |
| Embeddings & reranking | Voyage AI |
| Vector store | Qdrant |
| Symbol graph | SQLite |
| Answer generation | Claude (Anthropic API) |
| Interfaces | CLI (Typer), HTTP API (FastAPI) |

## Roadmap

| Milestone | Goal | Status |
|---|---|---|
| M0 | Project skeleton, config, CLI stubs | Done |
| M1 | Structure-aware chunker validated on the target repo ([report](reports/phase1.md)) | Done |
| M1b | SQLite symbol graph: definitions, imports, calls, inheritance, endpoint dependencies ([report](reports/graph.md)) | Done |
| M1c | Embeddings (Voyage), local Qdrant index, dense and sparse search, first baselines | Done |
| M2 | Incremental indexing: only changed chunks are embedded again, deleted code is cleaned from the index and the graph | Done |
| M3 | Hybrid retrieval (fusion of dense and sparse) with reranking, graph expansion and context packing ([report](reports/context-eval.md)) | Done |
| M4 | Cited answers via CLI and HTTP API | Done (`rag ask`, `rag serve`) |
| M5 | Evaluation and ablation results | Done: answer quality ([notes](notes/sprint-17.md)), ablation ([report](reports/ablation.md)) and a held-out evaluation of the defaults ([report](reports/heldout.md)) |

## Getting started

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), git.

```bash
git clone https://github.com/ErdemKoray/code-aware-rag
cd code-aware-rag
uv sync
cp .env.example .env
```

Fill in your API keys in `.env` when needed: `VOYAGE_API_KEY` is required to build the dense index and for dense search (`rag index`, `rag search --dense-only`); scanning, chunking, the graph and `rag search --sparse-only` need no key (the default hybrid search embeds the query, so it does).

Clone the target repository at its pinned version:

```bash
git clone https://github.com/fastapi/fastapi data/repos/fastapi
git -C data/repos/fastapi checkout 0.143.0
```

Check the setup:

```bash
uv run rag --help
uv run pytest
```

> **Windows Application Control:** if it blocks the launcher executables in `.venv\Scripts`, run the tools through Python instead: `uv run python -m coderag --help`, `uv run python -m pytest`, `uv run python -m ruff check .`

## Commands

### `rag scan [PATH]`

Lists the `.py` files that would be indexed. Without `PATH` it scans the pinned FastAPI clone.

```bash
uv run rag scan
uv run rag scan path/to/project
```

The report shows:

- how many files are included, and how many of them are tests (tests are tagged, not excluded);
- how many files are excluded, per reason: `symlink`, `gitignored`, `too_large`, `unreadable`;
- the pruned directories (version control, virtual environments, caches, `build`, `dist`, and also `docs_src` and `scripts`) and any directory that could not be listed;
- the five largest files and the scan time.

Only the root `.gitignore` is honoured. The size limit is `MAX_FILE_SIZE_BYTES` (default `500000`). The exit code is 2 if the path is missing, is not a directory or cannot be listed.

### `rag parse-debug FILE`

Parses one file with tree-sitter and prints its top-level syntax nodes with 1-based, inclusive line ranges.

```bash
uv run rag parse-debug data/repos/fastapi/fastapi/params.py
```

```text
has_error: False
import_statement       L1-1
import_from_statement  L2-2
...
class_definition       L19-23  name=ParamTypes
...
```

A file with syntax errors is still printed, with `has_error: True` and exit code 0. The exit code is 2 if the file cannot be read.

### `rag chunk-debug FILE`

Splits one file into chunks and prints each chunk's kind, line range, size and name.

```bash
uv run rag chunk-debug data/repos/fastapi/fastapi/encoders.py
```

```text
has_error: False
chunks: 9 (max size: 4000 bytes)
module    L1-49     1307 B  defines: Color, PyExtraColor
function  L52-54     111 B  isoformat
...
function  L129-218  2777 B  jsonable_encoder  [1/3]
...
```

Chunks follow the code structure:

- a module-level function, with its decorators and the comments directly above it, is one `function` chunk;
- a class with methods is split into a `class_header` (up to the first method), one `method` chunk per method and `class_block` chunks for code between them; a class without methods stays a single `class` chunk;
- the remaining module code forms `module` chunks; definitions inside `if` or `try` blocks stay there and are listed as `defines`;
- a chunk larger than `MAX_CHUNK_BYTES` (default `4000`) is cut into as few parts as possible (`[1/3]`), of similar size, between parameters and statements, by lines only as a last resort.

Every non-blank line belongs to exactly one chunk. Exit codes are the same as for `parse-debug`.

Each chunk also carries metadata, and its line shows what there is:

```text
function  L51-55  166 B  get_callable_dependency_class  imports=1  calls=1  routes: GET /callable-dependency-class  deps: CallableDependency
```

- `imports=N` and `calls=N`: the imports the chunk uses (only those names, not the whole file's imports) and the callees it calls; shown when not zero.
- `routes:` the FastAPI route decorators (`@app.get("/items")`) of the chunk's function, or declared inside it; `deps:` its `Depends(...)` / `Security(...)` targets, also through `Annotated[...]` and same-file aliases (`Security(...)` and `(alias)` are marked). A bare `Depends()` shows the annotated class.
- `--details` prints every field under the line (signature, decorators, docstring, imports, calls, routes, dependencies).
- `--embed-text` prints, under the line, the text that would be embedded: a header with path, name, kind and lines, the class context, the used imports and, on later parts of a split unit, the decorators, then the chunk's text unchanged.

```bash
uv run rag chunk-debug data/repos/fastapi/tests/test_dependency_class.py --details
```

```text
function  L51-55  166 B  get_callable_dependency_class  imports=1  calls=1  routes: GET /callable-dependency-class  deps: CallableDependency
    signature: async def get_callable_dependency_class(value: str, instance: CallableDependency = Depends()):
    decorators: @app.get("/callable-dependency-class")
    imports:
      from fastapi import Depends
    calls: instance
    routes:
      GET /callable-dependency-class -> get_callable_dependency_class (on app, line 51)
    dependencies:
      Depends CallableDependency [default] (line 53)
```

### `rag phase1-report`

Scans, parses and chunks the target repository, compares the result with Python's `ast` and prints a markdown report. This is how [reports/phase1.md](reports/phase1.md) is made.

```bash
uv run rag phase1-report --output reports/phase1.md
```

`--no-timings` skips the timing run, `--repo PATH` measures another directory. A test fails when the committed report no longer matches what the command prints.

### The symbol graph

`rag graph-build` builds a SQLite graph (default `data/index/graph.sqlite`, setting `GRAPH_DB_PATH`) from the chunks: files, symbols, imports, calls, inheritance, routes and dependencies. It is rebuilt from scratch each time (about 4 seconds for the FastAPI clone); `rag index` rebuilds it only when the files changed.

```bash
uv run rag graph-build
uv run rag symbol APIRouter.add_api_route
uv run rag callers add_api_route
uv run rag callees fastapi/routing.py::APIRouter.add_api_route
```

- A name is a plain name (`add_api_route`), a qualified one (`APIRouter.add_api_route`) or `path::qualified.name`. When several symbols match, all are listed.
- `rag symbol` shows the place, signature, bases, subclasses, routes, dependencies and call counts; `rag callers` and `rag callees` follow the calls. Callers of a name that could not be tied to a definition (`conn.close()`) are listed apart, by name only.
- A name is tied to a definition only through the file's own definitions and its imports, never by the bare name across the repository. Calls on instances (`client.get()`) are not tied, since there are no types.
- `--db PATH` selects another database and `--limit/-n` the number of rows. Exit codes: 1 if no symbol matches, 2 if there is no graph.

`rag graph-report --output reports/graph.md` measures the graph and prints [reports/graph.md](reports/graph.md): how many calls resolve and why the others do not, inheritance, endpoints and their dependencies, and names that several files define. A test fails when the committed report no longer matches.

### Embeddings

`coderag.embed` turns chunk texts into vectors. `Embedder` is the interface (`embed_documents`, `embed_query`, `dim`, `model`, call and token counters); `VoyageEmbedder` talks to the Voyage AI API and `FakeEmbedder` is a deterministic offline stand-in that every unit test uses.

- The model comes from the settings (`VOYAGE_MODEL`, default `voyage-4`; sprint 14 moved from `voyage-code-3`), the vector size from `EMBEDDING_DIM` (default `1024`). The key is `VOYAGE_API_KEY` in `.env`; it is never printed, logged or put in an error message.
- Documents and queries are sent with their own `input_type`, in requests of at most 128 texts, with a rate limit, and with exponential backoff on 429 and 5xx. Every call logs its tokens and its estimated cost (list price). The Batch API is not used.
- **Rate limits:** an account without a payment method may send 3 requests and 10,000 tokens a minute; the defaults follow that (`VOYAGE_REQUESTS_PER_MINUTE`, `VOYAGE_TOKENS_PER_MINUTE`). With a payment method set `2000` and `3000000`. If the service answers 429 with lower limits than the ones in use, the embedder follows them.
- `rag embed-estimate --output reports/embedding.md` estimates the tokens, the cost and the time of embedding the whole repository, without calling the API ([reports/embedding.md](reports/embedding.md)).
- Tests marked `live` call the real API (a few thousand tokens). A plain `pytest` does not select them; run `uv run python -m pytest -m live`. They are skipped without a key and never run in CI.

### The vector index

`coderag.index` keeps one point per chunk in a [Qdrant](https://qdrant.tech/) collection: two named vectors, a dense one (`dense`, cosine, the size of the embedder) and a sparse one (`sparse`, made on this machine from the same text), and a payload with `chunk_id`, `file_path`, `qualified_name`, `kind`, `start_line`, `end_line`, `is_test` and the chunk text. `file_path`, `kind` and `is_test` have payload indexes. The point id is a UUID made from the chunk id, so the same chunk is always the same point.

- **Where:** local mode, in the folder `QDRANT_PATH` (default `data/index/qdrant`, not committed); the collection is `QDRANT_COLLECTION` (default `chunks_hybrid`; the dense-only collection `chunks` of sprint 08 was dropped in sprint 10). To use a Qdrant server (for example in Docker) set one line in `.env`: `QDRANT_URL=http://localhost:6333`. Local mode lets one process open the folder at a time, so nothing can search while `rag index` runs.
- `rag index [--repo PATH] [--no-tests] [--recreate] [--dry-run] [--no-graph]` brings the index to the state of the repository, embedding only what is new or changed (see below). It is resumable too: what was embedded is stored after every group of 64 chunks, so after an error, a rate limit or Ctrl+C the same command continues where it stopped. `--no-tests` leaves the test files out of the index (not out of the graph); `--recreate` starts over (the collection and the manifest), needed after a change of model or vector size. The summary shows what was stored, embedded, moved and removed, the tokens, requests, cost at list price and time.
- `rag search "<question>" [--dense-only | --sparse-only] [--debug] [--kind KIND ...] [--no-tests] [-n N]` prints the best chunks: rank, score, `file:start-end`, qualified name and kind. By default the search is **hybrid**: the dense and the sparse channel are both asked and their lists fused (see below). `--dense-only` and `--sparse-only` ask one channel (at most one may be given); `--sparse-only` needs no API key and sends nothing, the others embed the query (a request to the embedding service). `--debug` (hybrid only) adds the rank and the score each channel gave a result, next to the fused score. `--rerank` (hybrid only) lets the reranking model read the best `--candidates` fused results with the question and sort them again (see "Reranking"); with `--debug` the table shows the rerank score and the place each result had before.

### Hybrid search

`coderag.index.fusion` asks each channel for its best `RRF_DEPTH` chunks and fuses the two lists with **reciprocal rank fusion**: a chunk scores the sum, over the channels that returned it, of `weight / (k + rank)` (ranks start at 1); a test chunk's score is multiplied by `RRF_TEST_WEIGHT`. Only ranks count, so the cosine score of the dense channel and the BM25 score of the sparse channel never have to be compared. Equal scores are ordered by file path, start line and chunk id, in the fusion and in each channel, so a result never depends on the order the index returns equal chunks in.

| Setting | Default | Meaning |
|---|---:|---|
| `RRF_K` | 10 | the constant `k`; the smaller, the more the top ranks of a channel count |
| `RRF_DENSE_WEIGHT` | 1.0 | weight of the dense channel |
| `RRF_SPARSE_WEIGHT` | 0.75 | weight of the sparse channel |
| `RRF_TEST_WEIGHT` | 0.8 | multiplies the score of test chunks (a chunk path that holds the query words promotes test files in the sparse channel) |
| `RRF_DEPTH` | 50 | results asked of each channel before fusing |

A weight of 0 leaves that channel (or the test chunks) out. The defaults come from `rag eval-sweep`, which runs the golden questions over a grid of settings, scores each with its neighbours on the grid (so a lucky spike does not win), checks the two halves of the golden set against each other and picks, among the settings within 0.01 of the best, the one closest to plain RRF (k=60, equal weights, test weight 1): [reports/hybrid-sweep.md](reports/hybrid-sweep.md). Plain RRF is what the settings give with `RRF_K=60 RRF_SPARSE_WEIGHT=1 RRF_TEST_WEIGHT=1`.

### Reranking

`coderag.rerank` puts the best fused results in another order: a reranking model reads the question together with each candidate and scores how well the candidate answers it. It needs a `VOYAGE_API_KEY`, sends the question and the candidate texts (one request per search) and is slower and dearer than the vector search, so it is **off unless asked for** (`--rerank`, or `RERANK_ENABLED=true`). The score of a candidate does not depend on the others (measured: the same candidate gets the same score in a list of 20 or of 50), so the number of candidates only decides how deep the reranker looks.

| Setting | Default | Meaning |
|---|---:|---|
| `RERANK_MODEL` | `rerank-3` | the Voyage reranker (`rerank-3-lite` is cheaper and quicker) |
| `RERANK_ENABLED` | false | `rag search` and `rag eval --mode hybrid` rerank without `--rerank` |
| `RERANK_CANDIDATES` | 50 | how many fused results the reranker reads (`--candidates`) |
| `RERANK_DOCUMENT` | `embedding` | what it reads of a chunk: `text` is the chunk as it is in the file; `embedding` is the text the embedding model got (path, name, class, imports, then the text), made again from the repository when the command starts (about 3 s) |
| `RERANK_CACHE_PATH` | `data/index/rerank_cache.sqlite` | what the reranker said (see below) |
| `RERANK_REQUESTS_PER_MINUTE`, `RERANK_TOKENS_PER_MINUTE` | 2000, 2 000 000 | the most the rerank model takes; the lower of these and the `VOYAGE_*` limits is used |

The service counts tokens as the query's tokens times the number of candidates plus the tokens of all candidates, about 18 000 tokens for a question with 50 candidates; the first 200 million tokens of `rerank-3` and `rerank-3-lite` are free for an account. `NoopReranker` (`coderag.rerank.noop`) keeps the order it is given. The sweep of the candidate number, of what the reranker reads and of the model, with the questions the rerank made worse, is in [notes/sprint-13.md](notes/sprint-13.md).

### Context: graph expansion and packing

`rag context "<question>" [--budget N] [--seeds N] [--per-result N] [--fill N] [--no-expand] [--no-tests]` prints the context a language model would be given for a question, exactly as it would go: the stdout is the pack and nothing else (a line with the blocks, tokens and chunks left out goes to stderr). It needs a graph (`rag index` builds it) and an embedding key (the query vector is cached).

1. **Search:** the first `--seeds` hybrid results. The context is not reranked (`RERANK_ENABLED` changes `rag search` and `rag eval` only).
2. **Expand** (`coderag.context.expand`): for each result the symbol graph (`coderag.graph.related`) gives related chunks: the *class* a method belongs to, the *dependencies* of an endpoint, the functions it *calls* and the functions that *call* it. At most `--per-result` are added per result, one relation after the other, so a result with many callers does not use all the room; a chunk is added once, and a result is not added again as a relation of another.
3. **Pack** (`coderag.context.pack`): duplicates are dropped, blocks that overlap or touch in a file are merged into one range, and the blocks are taken in order of priority (the results first, in their order, then what was added, then the further search results up to place `--fill`) while the **token budget** holds; the rest is left out and counted. The blocks are ordered by the most important block of their file, then by path and line, so the same input always gives the same text. Every block has a header `### path:start-end`, then a line with the names in it and why it is there (`search result 3`, `callee of app/main.py::read_items (result 1)`).

| Setting | Default | Meaning |
|---|---:|---|
| `CONTEXT_SEED_RESULTS` | 10 | search results put in the context |
| `CONTEXT_EXPAND_PER_RESULT` | 2 | chunks the graph adds per result (0: none) |
| `CONTEXT_TOKEN_BUDGET` | 8000 | the most the pack may hold (counted on the text that is printed) |
| `CONTEXT_FILL_RESULTS` | 50 | search results up to this place fill the room that the results and the graph leave (0: off), see [Held-out evaluation](#held-out-evaluation) |

`rag eval-context [-o FILE] [--seeds N] [--per-result N] [--budget N] [--no-grids]` measures it on the golden questions (the query vectors come from the cache: no request). It does not fill the budget, so what the graph adds can be told apart: **context recall** is the mean share of the expected files that have a block in the context, with and without the graph. On the 30 questions it is 0.778 without and **0.886 with** the graph (target: 0.80), 9 expected files came only from the graph, none was lost; flow questions stay the weakest (0.569). The report also has grids of the settings, the relations one by one, the questions where the graph only made noise (21.5% of the tokens are blocks in files nobody expected) and the files that are still missing: [reports/context-eval.md](reports/context-eval.md), decisions in [notes/sprint-14.md](notes/sprint-14.md).

### Cited answers

`rag ask "<question>"` answers a question about the code from the context of `rag context`, with a citation `[path:Lstart-end]` for every claim. It needs `ANTHROPIC_API_KEY` in `.env` (never printed or logged) and the Voyage key for the query vector.

- **The context** is the pack of the section above, written with the line number of the file before every line (the model cannot cite lines it cannot see), and the header of a block written as a citation is (`### path:L10-40`). `rag context` prints exactly this (`--no-numbered` leaves the numbers off; the token budget counts the text without them, which they enlarge by about 12-17%).
- **The prompt** (`coderag.generate.prompt`, version `v2`) says: use only the context, cite lines inside one block, say so when the context does not answer (and do not guess), answer in the language of the question. The first line of a reply is `STATUS: ANSWERED` or `STATUS: NOT_FOUND`; it is taken off before the answer is shown. The answer streams to the output; the model, tokens (input, written to and read from the prompt cache, output), cost, status and citations go to the error output.
- **Citations are checked** (`coderag.generate.citations`): each must fall inside one block of the context, same file, whole range. Invalid ones are listed with the reason (file not in the context, lines outside the blocks, a range over two blocks, no `L`); an answer that says it found something and cites nothing is flagged. `--strict` exits with 3 on either.
- **Two models:** `ANSWER_MODEL` (default `claude-haiku-5-5`, about 0.0022 $ a question) for development and `ANSWER_FINAL_MODEL` (`claude-sonnet-5-6`, about 0.036 $ a question, estimated from the length of the filled context; `rag ask --final`) for the final measurements. The list prices are in `coderag.generate.pricing` (checked against the pricing page on 2026-12-28); a model without a price gets no cost, never a guess.
- **Caches:** the instructions and the context each end with a prompt-cache breakpoint (a second question reads the instructions from the cache; the same question again reads the whole prompt). A question asked before with the same model, prompt version, settings and context is answered from `data/index/answer_cache.sqlite` without a request (`--no-cache` asks again).
- **Cost log and limit:** every answer is a line of `data/index/answer_log.jsonl` (tokens by kind, cost at the list price, what the run paid). A call that could take the sum paid past `ANSWER_SPEND_LIMIT_USD` (default 2) is refused before it is sent.

| Setting | Default | Meaning |
|---|---:|---|
| `ANSWER_MODEL` | `claude-haiku-5-5` | the development model |
| `ANSWER_FINAL_MODEL` | `claude-sonnet-5-6` | the model of the final measurements (`--final`) |
| `ANSWER_MAX_TOKENS` | 2000 | the most an answer may write |
| `ANSWER_EFFORT` | `low` | how hard the model thinks (`low` to `max`) |
| `ANSWER_CACHE_PATH`, `ANSWER_LOG_PATH` | `data/index/answer_cache.sqlite`, `answer_log.jsonl` | the answer cache and the cost log |
| `ANSWER_SPEND_LIMIT_USD` | 2.0 | the most the answer log and the judge log may add up to |
| `JUDGE_CACHE_PATH`, `JUDGE_LOG_PATH` | `data/index/judge_cache.sqlite`, `judge_log.jsonl` | the judge's cache and cost log (`rag eval --answers`) |

Tests never reach the API: they use `FakeGenerator` (same input, same answer, no network) and an automatic guard refuses any request from the SDK; the live smoke test (`uv run python -m pytest -m live`) is the only one that sends, costs about a tenth of a cent, and never runs in CI. Decisions, the checks of the sprint with sample answers and the spending: [notes/sprint-15.md](notes/sprint-15.md).

### HTTP API

`rag serve [--host H] [--port P]` runs the API (uvicorn). It listens on **127.0.0.1:8000** only; any other address needs `--allow-remote` (there is no authentication, and every request can spend the Voyage and Anthropic budget). Interactive docs are at `/docs`. Every route calls the same functions as the CLI (`coderag.service`); the API layer only turns requests into calls and results into JSON.

| Route | What it does |
|---|---|
| `POST /query` | The answer of `rag ask`, streamed as server-sent events |
| `POST /search` | Hybrid (or `dense` / `sparse`) search: ranked chunks with their lines, name, kind and score |
| `POST /context` | The context pack of `rag context` (text, tokens, blocks); like `/query` it takes `seeds`, `per_result`, `budget`, `fill` and `expand` |
| `GET /symbols/{name}` | What the graph says about a symbol, as data and as the text of `rag symbol` |
| `POST /index` | Start a background index job (`202`); `GET /index` and `GET /index/{id}` give its state and progress |
| `GET /health` | Whether there is an index and a graph, how many points, which keys are set (never the keys), the spend so far |

**The stream of `/query`** is `start` (model, blocks, tokens of the context), many `delta` (a piece of the answer, in order), `sources` (every block of the context with file, lines, names, score and whether a valid citation falls in it, and every citation with its check) and `done` (status, model, tokens, cost, what was paid, the spend so far and the limit). A failure after the first word ends the stream with an `error` event; one before it is an ordinary HTTP error with `{"code", "detail"}` (404 nothing found, 409 no index, 429 spend limit, 502 upstream failure, 503 key not set or an index job running).

```bash
curl -N -X POST http://127.0.0.1:8000/query -H "Content-Type: application/json" \
     -d '{"question": "How does OAuth2PasswordBearer read the token?"}'
```

**The index while the service runs.** Local Qdrant allows one process at a time, so the service opens the index when it starts and keeps it: `rag index` in another terminal is refused ("in use by another process"). Index through the service instead (`POST /index`, which uses the same code as `rag index`), or stop it first. While a job writes, the read routes answer `503 indexing` with `Retry-After`; one job runs at a time. A job may embed at most `API_INDEX_MAX_TOKENS` tokens (it fails before sending anything otherwise): a full index is run with `rag index`.

| Setting | Default | Meaning |
|---|---:|---|
| `API_HOST`, `API_PORT` | `127.0.0.1`, 8000 | where `rag serve` listens |
| `API_CORS_ORIGINS` | empty | allowed origins (comma-separated or a JSON list); empty adds no CORS headers |
| `API_INDEX_MAX_TOKENS` | 100000 | the most one index job may embed |
| `ANSWER_SPEND_LIMIT_USD` | 2.0 | applies to API answers too (they are in the same cost log) |

Tests use `TestClient` with the fake embedder and generator; no request leaves the machine. Decisions, the live check and the spending: [notes/sprint-16.md](notes/sprint-16.md).

### Incremental indexing

`rag index` compares what the repository says now with what the index holds, through a **manifest** (a SQLite file, default `data/index/manifest.sqlite`, setting `MANIFEST_PATH`) that has one row per chunk: its id, content hash, embedding-text hash and place.

- A chunk id is made from the code (path, name, kind and text), so an edited function has a new id and the old one goes. A chunk that is the same but stands on other lines (something was added above it) keeps its vector: only its payload is updated. A chunk whose embedding text changed, which includes its class header when a method was added, is embedded again. The line range and the part marker are not part of what decides this.
- **Points of deleted files and chunks are removed** from Qdrant and from the manifest. The **symbol graph** is kept in step too: it is compared with the files (path and sha256) and, if they differ, built again into a new file that replaces the old one when it is complete (a call is resolved through other files, so rows cannot be cut out one file at a time; it takes a couple of seconds). `--no-graph` leaves it alone.
- The sparse vector of a changed chunk is made again on this machine, and costs nothing. The weights depend on the average chunk length of the collection, which is kept in the collection and not changed by `rag index`; when the repository drifts more than 10 % from it the summary says so, and `rag reencode-sparse` brings them up to date.
- The manifest is written after Qdrant, and Qdrant is the truth: before a run the two are made to agree (a row without a point is dropped, a point without a row is taken in from its payload), so an interruption between the two, or an index made before the manifest existed, costs nothing.
- `rag index --dry-run` prints the files added, changed and deleted and the chunks to add, update, move and delete, with the tokens and cost that embedding them would take. It makes no embedder (no key is needed), sends nothing and writes nothing.
- `rag reencode-sparse [--collection NAME] [--repo PATH] [--no-tests]` makes the sparse vectors of a collection again in place, without touching the dense vectors or the payloads, and checks that nothing else moved.

### Measuring retrieval

`rag eval --mode dense|sparse|hybrid [--rerank] [--candidates N]` asks the 50 golden questions ([eval/README.md](eval/README.md)) of one way of searching the index, `10` results each, and measures where the expected files rank. Nothing is reranked or rewritten, so the numbers are what later sprints (rerank, graph expansion) have to beat. A hybrid run uses the `RRF_*` settings, which the run record keeps. With `--rerank` (mode `hybrid-rerank` in the record) the best `--candidates` fused results are reordered by the reranker; the record keeps the model, the candidates, what the reader got of a chunk, and the tokens and the latency (p50, p95) of the calls. **What the reranker said is cached** by model, query and the content hash of every candidate text in `data/index/rerank_cache.sqlite` (`RERANK_CACHE_PATH`), so a second run of the same evaluation sends nothing, needs no key and gives the same hits; the cached call keeps its original tokens and seconds, so the report still says what a call costs. Delete the file to ask the service again.

- **Measures:** *Hit@k* is the share of questions with a chunk of an expected file in the top k; *Recall@k* the mean share of the expected files that have a chunk in the top k; *MRR* the mean of 1 / rank of the first such chunk (0 if none in the top 10); *Place hit* a chunk that overlaps an expected line range, or is an expected symbol. k is 5 and 10. The report breaks them down by question type and by where the answer is (`source`: only in the project code, `tests`: only in test files, `mixed`), and lists the hits of every question.
- **Every run is kept** in `reports/eval/<time>-<mode>-<commit>.json` (everything, including the ranked hits) and `.md` (the report): the git commit of this project (and whether the tree had changes), the repository revision, the digest of the golden set, the mode and the settings of the index. `--no-save` prints the report instead; `--runs DIR` keeps them elsewhere.
- **`rag eval-compare A B`** lists what run B won and lost against run A, question by question (a run is a path, a file name or the start of an id), with the difference of every measure; `-o FILE` writes it.
- **The query vectors are cached.** A dense run embeds each question once; the vector is kept by model, vector size and text in `data/index/query_cache.sqlite` (`QUERY_CACHE_PATH`), so a question is never sent to the embedding service twice: a second run costs nothing, needs no key and gives exactly the same numbers. The cache never expires; delete the file to ask the service again.
- **`rag eval-sweep [-o FILE]`** collects the dense and sparse candidates of every golden question once (the query vectors come from the cache) and scores a grid of fusion settings on them: no further request, whatever the grid.
- **Another embedding model** is measured by building its index in a folder of its own, so the main index stays as it is (`voyage-4` was measured like this in sprint 13 and became the main model in sprint 14): `VOYAGE_MODEL=voyage-4 QDRANT_PATH=data/index/qdrant_voyage4 QDRANT_COLLECTION=chunks_voyage4 MANIFEST_PATH=data/index/manifest_voyage4.sqlite rag index --no-graph`, and the same variables in front of `rag eval`. Sprint 13 did this for `voyage-4`: the same 30 questions give the same results as with `voyage-code-3` (dense and hybrid, [reports/eval](reports/eval/): `dense-code3-vs-voyage4.md`, `hybrid-code3-vs-voyage4.md`), at a third of the list price and inside the free tokens of the service ([notes/sprint-13.md](notes/sprint-13.md)).
- Runs of the current state: [reports/eval/](reports/eval/) (dense, sparse, hybrid and hybrid with rerank, with their comparisons: `dense-vs-sparse.md`, `dense-vs-hybrid.md`, `sparse-vs-hybrid.md`, `hybrid-vs-rerank50.md`, `rerank30-embedding-vs-text.md`).

### Measuring answers

`rag eval --mode hybrid --answers` runs the retrieval measures above and, for every golden question, also answers it the way `rag ask` does and scores the answer. The 50 questions ([eval/README.md](eval/README.md)) each have 3 to 5 **key points**, the facts a correct answer states (`eval/answer_notes.jsonl`, written by a subagent from the FastAPI clone alone and checked line by line against it).

- **The judge** (`coderag.eval.judge`, rubric version `j2`) is a language model that reads the context the answer was written from, the key points and the answer, and scores 1 to 5 with a short reason: **correctness** (the key points are stated, nothing is wrong), **groundedness** (every claim stated as fact is in the context) and **citations** (claims are cited and the cited lines show them). It is not shown the citation checker's verdict, so the two stay independent. Judgements are cached (`JUDGE_CACHE_PATH`, default `data/index/judge_cache.sqlite`; the key has the rubric version, the model, the context and the answer) and every paid call is a line of `JUDGE_LOG_PATH` (`data/index/judge_log.jsonl`); `ANSWER_SPEND_LIMIT_USD` counts the answer log and the judge log together.
- **Runs:** development uses `ANSWER_MODEL` for the answers and the judge; `--final` uses `ANSWER_FINAL_MODEL` for both. `--judge-model M` changes the judge, `--judge-repeats N` scores every answer N times independently (the consistency check), `--also-judge M` (repeatable) lets another model score the same answers once, `--only g01,g07` limits the questions. The answer part of the record (`answers` in the run's JSON, a section "Answer quality" in its report) has the scores by question type and by where the answer is (`fastapi/`, `tests/`, both), the signals that need no model (the share of key points whose terms the answer names, expected files and places in the context, citations checked), a rule that says for a wrong answer whether the search or the generation failed, and every answer with the judge's reasons.
- **`rag eval-judge RUN... [-o FILE]`** says how far the judge can be trusted, from saved runs and without human scores: consistency (the same answers scored twice), agreement of two judges, and the scores against the signals that need no model. The judges and the answering model are Claude models, so a judge may favour its own family; the signals are the check against that. Results and decisions: [notes/sprint-17.md](notes/sprint-17.md), [reports/judge-reliability.md](reports/judge-reliability.md).

### Answer quality

What `rag eval --answers` found in sprint 17 on the 50 golden questions (hybrid search, graph-expanded context of `rag context` without filling the budget, which became the default later, answers by `rag ask`; runs in [reports/eval/](reports/eval/), full analysis in [notes/sprint-17.md](notes/sprint-17.md)):

| Answers by | Judge | Correctness (1-5) | Groundedness | Citations |
|---|---|---:|---:|---:|
| Haiku 5.5 (development) | Haiku 5.5 | 3.42 | 4.80 | 4.48 |
| **Sonnet 5.6 (final)** | **Sonnet 5.6** | **3.54** | 4.98 | 4.98 |
| Sonnet 5.6 | Haiku 5.5 | 3.38 | 4.82 | 4.40 |

- **Correctness is about 3.5 out of 5, and it varies by question type:** definitions 4.40, "how it works" 3.70, dependencies 3.50, multi-file 3.20, flow questions **2.90**. Where the answer lives (`fastapi/` or `tests/`) matters little (3.50 and 3.69).
- **The bottleneck is search, not the model.** The correctness score follows whether the code that shows each key point reached the context (Spearman 0.87), not which model wrote the answer. Of the 22 answers with correctness 3 or less, 14 are search failures (less than half of the key points had their code in the context) and 8 are generation failures; the five lowest-scored answers are all search failures, and they say so themselves ("the context does not show ..."). For flow questions only 44% of the key points' code is in the context.
- **Haiku and Sonnet give answers of the same quality here.** With the same judge, Sonnet's answers score 3.38 and Haiku's 3.42; Sonnet costs about 20 times more per answer ($0.029 against $0.0014, measured in this sprint). A better model does not help while the context lacks the code, so the next gains are in retrieval and context building (see the ablation below), not in a larger model.
- **What the judge's scores can and cannot tell you.** The correctness judge is reliable: scoring the same answers twice agrees (weighted kappa 0.92-0.94), two different judges agree (0.91), and the scores follow the signals that need no model (the share of key points the answer names, expected files and key points' code in the context). The **groundedness and citations scores are saturated** (about 98% of answers get a 5), so they cannot tell a good answer from a better one; the checks that would test them have almost nothing to find either (3 invalid citations in 504, 390 of 390 named identifiers in the context). They say "no problem found", not "A is better than B". And **the judges, the answering models and the writer of the key points are all Claude models**: a judge may favour its own family, and two Claude judges agreeing does not show that either is right. The only guard is the model-free signals, which exist for correctness alone. No human scored anything. The report with all the numbers: [reports/judge-reliability.md](reports/judge-reliability.md).

### Ablation

`rag ablation` asks the 50 golden questions of several configurations and writes [reports/ablation.md](reports/ablation.md): retrieval measures, context measures and answers by Haiku 5.5, judged by Haiku 5.5. The baseline is fixed-size chunks of about 500 tokens cut at line ends, without a syntax tree (`coderag.chunking.fixed`), in an index of their own.

| Configuration | Hit@10 | MRR | Context recall | Context tokens | Correctness (1-5) |
|---|---:|---:|---:|---:|---:|
| 1. fixed-size chunks, dense | 44/50 | 0.724 | 0.775 | 5,299 | 3.42 |
| 2. AST chunks, dense | 46/50 | 0.810 | 0.780 | 2,274 | 3.22 |
| 3. AST chunks, hybrid | 47/50 | 0.863 | 0.797 | 3,244 | 3.28 |
| 4. AST chunks, hybrid, graph (default until sprint 19) | 47/50 | 0.863 | 0.898 | 4,958 | 3.42 |
| 5. 4 + rerank | 48/50 | 0.853 | 0.908 | 5,136 | 3.68 |
| control: fixed-size, dense, budget filled | 44/50 | 0.724 | 0.847 | 7,935 | 3.62 |
| control: AST, dense, budget filled | 46/50 | 0.810 | 0.865 | 7,486 | 3.70 |
| control: AST, hybrid, budget filled | 47/50 | 0.863 | 0.892 | 7,967 | 3.64 |

- **The structured pipeline improves retrieval and context recall:** MRR 0.72 → 0.86 and context recall 0.78 → 0.90 from the fixed-size baseline to configuration 4.
- **Answer correctness does not follow from that yet.** It depends most on how much of the code that answers the question is in the context. Configuration 4 and the baseline both score 3.42; filling the 8,000-token budget with more results (the controls, 3.62 to 3.70) or reordering with the reranker (3.68, +0.26 over 4, interval above 0) scores higher. With the same amount of context AST chunks and fixed-size chunks are within the noise (3.70 and 3.62).
- **"Fill the budget" was found after the first results**, on the same 50 questions, so the ablation could not verify it. The held-out evaluation below did.
- **Limits:** 50 questions about one repository; the pipeline's settings were tuned on these same questions and the baseline was not tuned at all; the judge, the answering model and the writer of the key points are all Claude models, and no human scored anything.

The command builds the index of the fixed-size chunks on its first run (about 730,000 embedding tokens; `--max-embed-tokens` limits it) in `ABLATION_QDRANT_PATH` (default `data/index/qdrant_fixed`) and only reads the main index. Query vectors, rerank calls, answers and judgements are cached, so a second run sends nothing and writes the same report. `--configs` picks some of them; the rerank configuration (`5`) takes about 900,000 rerank tokens when not cached. The findings in words are kept in [eval/ablation_commentary.md](eval/ablation_commentary.md). Decisions and spending: [notes/sprint-18.md](notes/sprint-18.md).

### Held-out evaluation

`rag heldout` chooses between four settings on 25 questions that no setting was ever chosen on ([eval/heldout.jsonl](eval/heldout.jsonl); writers that saw neither this project's code nor the golden set wrote the questions and their key points). The rule that reads the result was committed **before** the measurement: a change becomes the default only if the 95% interval of the paired difference of correctness is above 0, and the cheaper of two that pass is kept unless the dearer one also passes against it. Full report: [reports/heldout.md](reports/heldout.md).

| Setting | Correctness (1-5) | Against A | Context tokens | Answer cost (Haiku) |
|---|---:|---:|---:|---:|
| A. the default until sprint 19 | 3.98 | | 4,525 | $0.0014 |
| **B. budget filled (the default now)** | **4.30** | +0.32 [+0.04, +0.62] | 7,971 | $0.0022 |
| C. rerank | 4.24 | +0.26 [+0.08, +0.48] | 4,548 | $0.0015 |
| D. rerank + budget filled | 4.52 | +0.54 [+0.22, +0.88] | 7,949 | $0.0022 |

- **The defaults in use:** the hybrid search's first 10 results, at most 2 graph additions for each, the 8,000-token budget filled with further results up to place 50 (`CONTEXT_FILL_RESULTS=50`), no reranking (`RERANK_ENABLED=false`).
- **D has the highest mean and did not pass against B** (+0.22 [+0.00, +0.46]: the lower end is on 0). With the reranker a question would take about 17,900 more Voyage tokens and 0.54 s (median; 0.96 s at the 95th percentile), and `rag ask` cannot use it without a code change.
- **The levels are not comparable with the golden set's** (these questions are narrower and each score is the mean of two scorings); only the differences mean something. 25 questions, one repository, Claude models as writers and judge.
- The held-out set is never used to choose a setting ([eval/README.md](eval/README.md) has the rule and the record of its uses). Decisions and spending: [notes/sprint-19.md](notes/sprint-19.md).

### Sparse (word) search

The sparse channel looks for the words of the query in the words of the chunks, which is what finds an exact identifier. It is computed on this machine; the embedding service is not involved.

- **Tokens** (`coderag.index.sparse`): a word is cut into pieces at underscores and at the capitals of camelCase, and kept whole too, all lower case: `OAuth2PasswordBearer` gives `oauth2passwordbearer`, `oauth2`, `password`, `bearer`; `add_api_route` gives `add_api_route`, `add`, `api`, `route`. Numbers stay (`422`), one-letter tokens go.
- **Weights:** a chunk's weight for a term is the saturated, length-normalised term frequency of BM25; Qdrant multiplies it by the inverse document frequency of the term at query time (the `IDF` modifier of the sparse vector), so the weights follow the collection as chunks come and go. The text is the embedding text of the chunk (its path, name and context included) without the line numbers. The score is the BM25 score.
- `rag migrate-sparse [--source chunks] [--target NAME] [--no-tests] [--recreate] [--samples N] [--verify-only]` builds a dense + sparse collection from a dense-only one without embedding anything: the dense vectors are read out of the old collection and written as they are, the sparse ones are made from the chunks. It refuses a source that is not exactly the chunks of the repository, and then checks the copy: the point counts and ids, and for a random sample (all points with a large `--samples`) the payload, the dense vector (within rounding), the sparse vector, and that a dense search gives the same chunks in both collections.
- `rag compare-queries --output reports/identifier-queries.md` shows the first results of the sparse (and, with `--with-dense`, the dense) search for the identifiers in `eval/identifier_queries.txt`, side by side ([reports/identifier-queries.md](reports/identifier-queries.md)).

## Target repository

Development and evaluation run against a pinned version of the [FastAPI](https://github.com/fastapi/fastapi) source code, so results stay comparable over time. A test checks that the local clone is at this version.

- Tag: `0.143.0`
- Commit: `f5c6e9b4f9cadc1bf0f9a1fd672e621206b63007`

## Project structure

```
src/coderag/
  __main__.py     # `python -m coderag` entry point
  cli.py          # `rag` command-line interface
  config.py       # settings loaded from the environment and .env
  scan.py         # finds the .py files to index
  parsing/
    python.py     # tree-sitter parser and line ranges
  chunking/
    model.py      # the Chunk record (with Route and Dependency) and its ids
    chunker.py    # splits a file along its structure
    split.py      # cuts oversized chunks into parts of similar size at syntax boundaries
    fixed.py      # the baseline of the ablation: fixed-size pieces cut at line ends
    definition.py # signature, decorators and docstring of a definition
    imports.py    # which imports a piece of code uses
    calls.py      # the calls a piece of code makes, and how far they can be resolved
    fastapi.py    # FastAPI routes and Depends / Security dependencies
  embed/
    text.py       # the text that goes to the embedding model for a chunk
    base.py       # the Embedder interface, its counters and EmbeddingError
    fake.py       # deterministic offline embedder for tests
    voyage.py     # Voyage AI client: input types, batches, rate limit, retries, logging
    cache.py      # cache of query vectors by model, size and text
    batching.py   # splits texts into requests
    limits.py     # rate limiter and backoff
    tokens.py     # token estimates without an API call
    pricing.py    # list price of a model
    estimate.py   # tokens, cost and time of embedding a whole repository
  index/
    store.py      # the Qdrant collection: point ids, payload, upsert, dense and sparse search
    fusion.py     # reciprocal rank fusion of the two channels, hybrid search
    sparse.py     # the code tokenizer and the BM25-style sparse encoder (local)
    pipeline.py   # chunks into the store: incremental, resumable
    manifest.py   # the SQLite manifest: one row per chunk
    plan.py       # what to embed, move and remove, from the manifest and the chunks
    reencode.py   # the sparse vectors again, in place
    migrate.py    # dense-only collection into a dense + sparse one, and the check of the copy
  rerank/
    base.py       # the Reranker interface, what a call returns
    voyage.py     # the Voyage reranker (HTTP, rate limits, retries)
    noop.py       # a reranker that keeps the order
    cache.py      # the cache of rerank answers (model + query + candidate hashes)
    documents.py  # what the reranker reads of a chunk: text or embedding text
    pipeline.py   # candidates in, candidates sorted by the score out
    summary.py    # tokens and latency of a run's rerank calls
  graph/
    schema.py     # the SQLite tables and the schema version
    modules.py    # file path <-> module name, standard library check
    model.py      # the Symbol record
    resolve.py    # ties a name to a definition through the import map
    build.py      # fills the tables from the chunks
    query.py      # symbol, callers and callees queries and their output
    report.py     # measures the graph and renders the report
    sync.py       # keeps the graph in step with the repository
    related.py    # the symbols near a symbol: class, dependencies, callees, callers
  context/
    expand.py     # the results plus what the graph adds, as prioritised pieces
    pack.py       # merges and orders the pieces within a token budget
    build.py      # search results in, the pack out (settings -> parameters)
  generate/
    base.py       # the Generator interface, the request, the usage of a call
    prompt.py     # the instructions of the answer and their version
    claude.py     # the Anthropic generator: streamed, prompt-cache breakpoints
    fake.py       # a generator without a network, for the tests
    citations.py  # reads the citations of an answer and checks them against the context
    answer.py     # context in, cited answer out: cache, status line, citation check, log
    cache.py      # the cache of answers (model, prompt version, question, context)
    log.py        # the line per answer with tokens and cost, and the spend so far
    pricing.py    # list prices of the answer models
    sources.py    # the blocks an answer was written from and which of them it cited
  service/
    retrieval.py  # search and context, the steps the CLI and the API share
    indexing.py   # bring the index and the graph up to date (the steps of `rag index`)
    engine.py     # what a running service holds: the index, the models, the lock, the jobs
    stream.py     # an answer produced on a thread and read as events
    jobs.py       # background index jobs, one at a time
    errors.py     # the error codes a client can act on
  api/
    schemas.py    # request and response models
    sse.py        # the events of /query as server-sent events
    app.py        # the routes and the app (no logic of its own)
  eval/
    ast_check.py  # compares the chunks with Python's own parser
    markdown.py   # number, table and timing-block helpers for the reports
    phase1.py     # measures phase 1 and renders the report
    golden.py     # loads and checks the golden set
    retrieval.py  # the golden questions asked of a search function, and where the answers rank
    metrics.py    # hit@k, recall@k, MRR, and their breakdowns
    run.py        # a saved run: the JSON file, the report, the git state
    diff.py       # two runs compared: questions won and lost
    queries.py    # the identifier queries, dense and sparse side by side
    sweep.py      # the fusion settings tried on the golden set, and the choice
    context_eval.py # context recall with and without the graph, grids, noise, missing files
    answer_notes.py # the key points of every question, checked against the clone
    judge.py      # the LLM judge: rubric, cached and logged scoring
    answers.py    # the questions answered and judged: records, signals, cause of a failure
    answer_report.py # the answer part of a report
    reliability.py # consistency, agreement and signal checks of the judge
    stats.py      # kappa, Spearman, agreement, paired differences
    ablation.py   # the configurations of the ablation: their search and context
    ablation_report.py # the ablation report from the runs of the configurations
    heldout.py    # the held-out evaluation: its configurations, its rule and its report
eval/             # golden set and held-out set (questions, expected files and symbols, key points), identifier queries
reports/          # generated reports (phase1.md, graph.md, embedding.md, indexing.md, identifier-queries.md, hybrid-sweep.md, context-eval.md, judge-reliability.md, ablation.md, heldout.md); reports/eval/ holds the evaluation runs
tests/            # unit tests (those that need the clone are skipped without it)
notes/            # sprint notes and design decisions (in Turkish)
data/repos/       # target repositories (not committed)
data/out/         # temporary output (not committed)
```

## Development

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## License

[MIT](LICENSE)