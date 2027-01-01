# Reference

Commands, settings and how each part works. The overview is in the [README](../README.md); the plan for what comes next is in the [roadmap](roadmap.md).

On Windows, when Application Control blocks the launchers in `.venv\Scripts`, write `uv run python -m coderag` wherever this page says `uv run rag`, and `uv run python -m pytest` for `uv run pytest`.

## Running with Docker

`docker-compose.yml` runs the whole stack on this machine: PostgreSQL, a Qdrant server, the API with the web page, and the worker, which runs the [index jobs](#index-jobs). There is no HTTPS proxy yet; every port is published on **127.0.0.1** only.

```powershell
docker compose up -d --build --wait     # build the image and start; waits until healthy
docker compose ps                        # state of the services
docker compose logs -f api               # its logs, one JSON object a line
docker compose down                      # stop; the volumes (the data) are kept
```

| Service | What it does | Published port |
|---|---|---|
| `postgres` | the events and the spend ledger | 5432 (`CODERAG_POSTGRES_PORT`) |
| `qdrant` | the vector indexes (server mode) | 6333 (`CODERAG_QDRANT_PORT`) |
| `migrate` | runs `rag db upgrade` and ends; the others wait for it | |
| `api` | `rag serve`: the web page and the HTTP API | 8000 (`CODERAG_API_PORT`) |
| `worker` | `rag worker`: runs the queued [index jobs](#index-jobs) | |

- **Settings and keys** come from `.env` at run time; none is in the image (`.dockerignore` lets only the package's own files into the build). The stack sets the addresses itself (`DATABASE_URL`, `QDRANT_URL`, the paths), whatever `.env` says. Set `POSTGRES_PASSWORD` (letters and digits) to something other than the default before the stack is reachable by anyone else.
- **Data** is in named volumes: `coderag_postgres-data`, `coderag_qdrant-data`, and `coderag_app-data` (per repository: the symbol graph, the manifests and the caches). `docker compose down --volumes` deletes them, the spend ledger included.
- **The repositories** are not copied into anything: `./data/repos` (or `CODERAG_REPOS`) is mounted read-only. `CODERAG_REPO` names the folder in it that an empty stack registers by itself (default `fastapi`); others are added with `rag repo add` ([Repositories](#repositories)).

**The index.** A new stack has an empty index. A local index (code and documentation) is copied to the server as it is, without embedding anything, and the symbol graph and the file records are then made inside the stack:

```powershell
uv run rag copy-index --url http://127.0.0.1:6333        # points, vectors, payloads; then checked
docker compose run --rm api rag index --dry-run           # must say: 0 chunks to embed
docker compose run --rm api rag index --max-tokens 0      # graph and file records; embeds nothing
```

Each further repository is copied with `copy-index --repo <id>`, registered in the stack under the same collection (`rag repo list` shows it on the host) and indexed there. Give `--scope` as the host has it (`rag repo list` shows it): with another one the run would want to embed.

```powershell
uv run rag copy-index --repo click --url http://127.0.0.1:6333
docker compose run --rm api rag repo add click data/repos/click --collection repo_click --scope adapters
docker compose run --rm api rag index --repo click --max-tokens 0
```

**A stack made before sprint 23** is brought up to date with `docker compose up -d --build --wait` (the database is migrated) followed by the commands above. The repository it served is registered by itself, with its index as it is.

Without a local index, `docker compose run --rm api rag index` builds one in the server (a full index costs Voyage tokens, see [Getting started](../README.md#getting-started)).

**Windows.** Docker Desktop with the WSL 2 backend. It needs the Windows feature *Virtual Machine Platform* (and virtualization on in the firmware): without it images can be built and containers created, but none starts, so check `docker run --rm hello-world` first. A terminal (or editor) opened before Docker was installed does not have `docker` on its `PATH`: open a new one. A per-user installation is under `%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin`. The repository is mounted as the files are on disk, so the container chunks the same bytes (and line endings) as the host.

**Smoke test.** `uv run python scripts/smoke.py` builds the stack as a project of its own (other ports, its own volumes, removed at the end), checks that `/health` is green and that the repository is registered, seeds a few chunks with the fake embedder, searches them, and reads the event and the logs back. It then runs the [job queue](#index-jobs) on the stack, with the worker replaced by one that embeds with the fake embedder: three jobs at the same time, the progress read from the API, a repository over a limit, a cancelled job, and a worker container killed in mid-job whose job another finishes. It needs no key; CI runs it as a job of its own.

**Commands on the host against the stack.** `QDRANT_URL=http://127.0.0.1:6333` points the host's commands at the server, and `DATABASE_URL=postgresql://coderag:coderag@127.0.0.1:5432/coderag` at its database, so that the host and the stack share one spend ledger. Without them the host keeps using the local folder and the SQLite file, with a ledger of its own. The stack cannot see the host's old cost logs: to take them into its database, run `rag db upgrade` on the host with that `DATABASE_URL`.

## Repositories

Several repositories can be indexed side by side. Each is **registered** under an id (lower case letters, digits, `-` and `_`) and has three Qdrant collections (code, documentation and [sections of other files](#what-is-read)) and a data folder (manifests, symbol graph, caches) of its own, so nothing of one can be found through another: not by search, not through the graph, not from a cache.

```powershell
uv run rag repo add click data/repos/click     # nothing is read or sent yet; --scope: see below
uv run rag repo coverage click --scan          # what there is and how it would be read (free)
uv run rag index --repo click                  # index it
uv run rag ask --repo click "What does the version option rely on?"
uv run rag repo list
uv run rag repo coverage click                 # what became of every file
uv run rag repo remove click                   # asks first; --yes does not
```

- **Which one:** every command that needs a repository takes `--repo ID`. Without it: `DEFAULT_REPO`, else the only registered one, else `fastapi`.
- **The first repository needs no command.** While nothing is registered, the repository of `REPO_PATH` (default `data/repos/fastapi`; the older name `FASTAPI_REPO_PATH` works too) is registered by itself, with the index of `INDEX_DIR` if there is one, by `rag index`, `rag graph-build` and `rag serve`, and by the first command that finds its index. An index made before sprint 23 is taken over as it is.
- **After that** `REPO_PATH`, `INDEX_DIR` and `QDRANT_COLLECTION` no longer choose a repository. A command without `--repo` whose setting disagrees with the registry stops with an error instead of quietly using another one.
- **Names and places:** a repository added later gets the collections `repo_<id>`, `repo_<id>_docs` and `repo_<id>_sections` and the folder `data/index/repos/<id>`. `--collection` and `--data-dir` take over an index that exists already, without embedding it again. In local mode all collections share the folder `QDRANT_PATH`; the database is shared too.
- **Removing** deletes the collections, manifests, graph, caches, file records and events of the repository. The source folder is not touched. What was spent stays on record (it names no repository, and the spend limits are counted from it). The cost logs of before sprint 22 (`data/index/*.jsonl`) are not split by repository and are left as they are. Stop `rag serve` first in local mode.

In a `src` layout the code is found by its installed name (`src/click/core.py` is `click.core`). What the pipeline assumes about FastAPI-like repositories is listed in [reports/second-repo.md](../reports/second-repo.md).

### What is read

A repository has a **scope**, chosen when it is registered:

| `--scope` | What is read |
|---|---|
| `all` (default of `rag repo add`) | every text file, with its [secrets masked](#secrets-in-the-files) |
| `adapters` | Python and Markdown only, as they are. The repository that registers itself has this one (`REPO_SCOPE`), and so has every repository from before sprint 26 |

In the scope `all` a file is read by the first layer that takes it:

- **adapter**: Python and Markdown, as always, and TypeScript and JavaScript (with TSX and JSX). For these two, imports (with the aliases of `tsconfig.json` and the packages of a workspace), objects and hooks are followed, and the graph holds the API calls (`fetch`, `axios`, clients of the project's own), React components and hooks, and the routes of React Router and Next.js. Contexts do not follow these links by default ([`CONTEXT_LINKS`](#context-graph-expansion-and-packing)). C# too: calls are followed by type, through interfaces and the dependency injection container, and the graph holds the endpoints of ASP.NET Core, the registered services and the uses of Entity Framework ([how](adapters.md#the-c-adapter)). Calls to an API are tied to the endpoints that answer them ([how](adapters.md#from-a-call-to-its-endpoint)), and SQL written as text in Python and TypeScript to its tables ([how](adapters.md#sql-as-text));
- **basic**: Java, Go, Rust, PHP and Ruby are cut at their functions, classes and methods, and their calls and base classes are tied by name. No imports or types are followed, and a method called on an object stays open ([why](adapters.md#the-three-layers));
- **sections**: YAML and JSON by their top keys (a Kubernetes document by kind and name), SQL by statement, Dockerfiles by stage, all other text (Kotlin, Elixir, shell, TOML, ...) in blocks of lines.

Code of every language goes into the code collection. Sections go into a collection of their own and enter a search or a context **only when they are asked for**: `--sources sections` (CLI) or `"sources": "sections"` (API). Whether and how they should be mixed in has not been measured yet.

To change the scope of a repository, remove it and add it again.

#### Secrets in the files

In the scope `all` secrets are replaced by `MASKED_SECRET` before a file is read, so they are not in the embedding texts, Qdrant, the graph, the manifests or the logs, and `GET /repos/{repo}/code` shows the masked line. Masked are: values of names such as `password`, `client_secret`, `token` or `apiKey`; passwords in connection strings and URLs; keys in a known format (AWS, GitHub, Stripe, Slack, Google, JWT); private keys. Files that hold nothing else (`.env`, `*.pem`, `id_rsa`, `.npmrc`, ...) are never opened. A file with a secret whose end cannot be told is left out (`secret`).

**What it cannot see:** a secret under a harmless name in no known format, and values in the column list of an SQL `INSERT`. In the scope `adapters` nothing is masked.

### Documentation

`rag index` also indexes the Markdown files of the repository, one chunk per heading section, into the repository's documentation collection. Being a collection of its own, it never changes how code is ranked (in one collection the word statistics of the sparse search would shift).

- A chunk's text is the lines of the file as they are, so a citation points at real lines. FastAPI's documentation includes code from `docs_src/` by a directive; the code is not pasted into the text, and the included paths are kept with the chunk (`includes` in its payload).
- **English only.** Translations (`docs/<language>/` next to `docs/en/`) and changelogs (`release-notes.md`, `CHANGES.md` and the like) are left out, and recorded as such.
- **Searching it:** `rag search --sources docs "..."`.
- **In a question's context:** `rag context` and `rag ask` take `--sources auto|code|docs|all|sections`. `all` adds documentation to the code; `docs` gives the documentation only. `code` gives the code only; `auto`, the default, does what `CONTEXT_DOCS` says.

| Setting | Default | Meaning |
|---|---:|---|
| `CONTEXT_DOCS` | `extra` | `off`: code only. `share`: documentation takes its tokens out of the budget. `gate`: only when a section is nearer to the question than the code is (by `CONTEXT_DOCS_MARGIN`). `extra`: the code context unchanged, up to 1,500 tokens of documentation on top |
| `CONTEXT_DOCS_MARGIN` | 0.0 | the margin of `gate`, in cosine similarity |

`extra` is the default because it held two rules, each written before its measurement ([eval/README.md](../eval/README.md)):

- **What reaches the context** ([reports/docs_context.md](../reports/docs_context.md), `uv run python -m coderag.eval.docs_context measure`): none of the 60 code questions and none of the 25 held-out ones lost an expected file, and of 16 installation and architecture questions 16 had an expected file in the context, 14 an expected section.
- **What it does to answers** ([reports/docs_answers.md](../reports/docs_answers.md), `uv run python -m coderag.eval.docs_answers run --max-usd N`): correctness on the documentation questions rose from 2.38 to 4.16; on the FastAPI golden set it went 3.62 → 3.73, on click stayed 3.85, on the held-out set 4.30 → 4.28; no code question dropped by 2 points or more. The documentation set is small and its writer was not blind to the project.

A question costs about 1,250 more tokens of context (about $0.0025 instead of $0.0022 with Haiku). A repository without Markdown gets the code context as before. Decisions: [notes/sprint-23.md](../notes/sprint-23.md).

### Coverage

Every index run records what became of every file: how it was read (`code`, `docs`, `basic`, `sections`) or why it was `excluded`. `rag repo coverage <id>` shows a table by language (files, the layer that read them, chunks, masked secrets) and the counts of the reasons; `--reason translation` lists the files left out for one reason, `--files` every file, `--json` prints the report as JSON. `--scan` reads the source now instead of the record: nothing is sent, indexed or kept. The API has the same report at `GET /repos/{repo}/coverage` (`?entries=true` lists the files, `?reason=` those of one reason).

| Reason | The file is |
|---|---|
| `tool_directory` | in a folder a tool made (`.git`, `.venv`, caches, `build`, `dist`); one record per folder |
| `pruned_dir` | in a folder the scanner leaves out (`docs_src`, `scripts`); scope `adapters` only |
| `symlink`, `gitignored`, `too_large`, `unreadable` | what the name says ([`rag scan`](#rag-scan-path)) |
| `translation`, `changelog` | documentation left out, see above |
| `unsupported_language` | neither Python nor Markdown; scope `adapters` only |
| `secret_file`, `secret` | known by its name to hold secrets; or holds one that could not be masked |
| `lock_file` | written by a package manager (`package-lock.json`, `go.sum`, `uv.lock`, ...) |
| `binary`, `encoding` | not text, by name or content; or text in UTF-16 |
| `generated` | made by a tool, by its name (`*_pb2.py`, `*.pb.go`, `*.g.cs`) or by what its first comment says |
| `minified` | `*.min.js` and the like, or more than 200 bytes a line on average |
| `data` | CSV, notebooks, SVG, translations, test data in JSON or YAML, a JSON list of 20 or more records that is most of its file, any other JSON over 20 kB (known configuration such as `package.json`, `tsconfig.json` or an OpenAPI file excepted), other sections over 100 kB |
| `tests_left_out`, `not_indexed` | skipped by `--no-tests` or `--no-docs` (which leaves the sections alone too) |

In the scope `all` every `.gitignore` of the repository counts, and an ignored folder is one record; `target`, `bin`, `obj` and `vendor` are tool folders when the project file that makes them (`Cargo.toml`, `*.csproj`, `go.mod`, ...) stands beside them.

#### Calls to an API

Where the code of a front end calls an API, the report also says how many of these calls have their endpoint in the same repository, and why the others have none ([how they are tied](adapters.md#from-a-call-to-its-endpoint)):

```
calls to an API                 63
matched                         60
ambiguous                       0
unmatched:open                  2
unmatched:external              1
(not counted above: 7 whose path is a parameter of the function around them, 0 in tests)
```

`--calls` lists every call with its place, the endpoints that answer it or the reason, and what brought the two paths together (a proxy, a prefix); `--calls --reason ambiguous` shows only the calls with that status or reason, `--json` gives the list as JSON.

| Reason | Nothing answers the call because |
|---|---|
| `no_endpoints` | no adapter finds endpoints in this repository (an Express back end, for example) |
| `external` | it goes to another server |
| `open` | its path is not known; the reason stands beside it (`computed`, `parameter`, ...) |
| `method` | the path is there, for other methods |
| `missing` | no endpoint has the path |

In the API the numbers are in `calls` of `GET /repos/{repo}/coverage` (`null` while an index job runs, and without a graph that links calls), the list is `GET /repos/{repo}/coverage/calls` with `?status=` and `?reason=`. Calls are read in the scope `all` only, since the scope `adapters` leaves the front end out. Python code that sends requests (`httpx`, `requests`) is not read for them.

## Index jobs

`POST /repos/{repo}/index` and `rag index --queue` make a **job**: a row of the `jobs` table of the [database](#events-and-the-database) with its options, state and progress. A repository has at most one job that is queued or running.

```powershell
docker compose run --rm api rag index --repo click --queue    # queue it; the worker takes it
docker compose run --rm api rag jobs list                     # newest first (--repo, --limit)
docker compose run --rm api rag jobs show <id>                # progress, result or the reason it failed
docker compose run --rm api rag jobs cancel <id>
```

- **Who runs it.** With a Qdrant server (`QDRANT_URL`, as in the compose stack) `rag worker` does, up to `WORKER_CONCURRENCY` jobs at the same time, which share one rate limit for the embedding service. A local index folder can be opened by one process only, so there the API runs its jobs itself, one at a time, and `rag index --queue` is refused. `rag index` without `--queue` runs in the command, and holds its repository as a job of its own, so no worker writes the same index meanwhile.
- **States:** `queued`, `running`, `succeeded`, `failed`, `cancelled`. While it runs, `phase` is `reading`, `code`, `docs` or `sections`, and `done` of `total` counts the chunks.
- **Resume.** Chunks are stored after every group of 64, so a job that is taken up again embeds only what is missing, and a `recreate` that was done is not done again. A worker reports every 10 seconds; a job whose worker was silent for 60 is taken by another. A worker that is stopped gives its jobs back after the group in hand. A job is tried at most 3 times.
- **Failures.** Only what may pass by itself is tried again: a network error, a 429 or a 5xx that outlasted the embedder's own retries. The wait is `JOB_RETRY_SECONDS`, then twice that. Everything else (a repository over a limit, a wrong key, another 4xx, a missing setting) fails at once. A failed job keeps its reason.
- **Cancel.** A queued job ends at once; a running one stops after the group in hand, which is stored.
- **An incomplete index is said, not hidden.** A job (or a `rag index`) that began to write and ended before the indexes were up to date leaves the repository marked. Search, context and answers still work and carry a warning: the `warning` field of `search`, `context`, the `start` event of `query` and `GET /repos/{repo}`, a line on the error output of the CLI, and a notice on the web page. The next run that succeeds removes the mark (one with `--no-docs` does not, when the repository has a documentation index).

**Limits of a repository.** A run over one of them is refused before anything is sent to the embedding service, with the number and the setting in the message. They count the whole repository, not only what changed.

| Setting | Default | Meaning |
|---|---:|---|
| `REPO_MAX_FILES` | 5 000 | files to index (code, documentation and sections) |
| `REPO_MAX_BYTES` | 20 000 000 | bytes of those files |
| `REPO_MAX_TOKENS` | 2 000 000 | estimated embedding tokens of their chunks |
| `WORKER_CONCURRENCY` | 3 | jobs one worker runs at the same time (1 to 16) |
| `JOB_RETRY_SECONDS` | 30 | the first wait before a failed job is tried again |

What was measured: [reports/job_queue.md](../reports/job_queue.md). Decisions: [notes/sprint-24.md](../notes/sprint-24.md).

## Commands

### `rag scan [PATH]`

Lists the `.py` files that would be indexed. Without `PATH` it scans the configured repository (`REPO_PATH`, by default the pinned FastAPI clone).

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

Scans, parses and chunks the target repository, compares the result with Python's `ast` and prints a markdown report. This is how [reports/phase1.md](../reports/phase1.md) is made.

```bash
uv run rag phase1-report --output reports/phase1.md
```

`--no-timings` skips the timing run, `--repo ID` measures another registered repository. A test fails when the committed report no longer matches what the command prints.

### The symbol graph

`rag graph-build` builds a SQLite graph (`graph.sqlite` in the repository's data folder; for the first repository `data/index/graph.sqlite`, setting `GRAPH_DB_PATH`) from the chunks: files, symbols, imports, calls, inheritance, routes and dependencies. It is rebuilt from scratch each time (about 4 seconds for the FastAPI clone); `rag index` rebuilds it only when the files changed, or when a reader or the linker of calls has another version.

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

`rag graph-report --output reports/graph.md` measures the graph and prints [reports/graph.md](../reports/graph.md): how many calls resolve and why the others do not, inheritance, endpoints and their dependencies, and names that several files define. A test fails when the committed report no longer matches.

### Embeddings

`coderag.embed` turns chunk texts into vectors. `Embedder` is the interface (`embed_documents`, `embed_query`, `dim`, `model`, call and token counters); `VoyageEmbedder` talks to the Voyage AI API and `FakeEmbedder` is a deterministic offline stand-in that every unit test uses.

- The model comes from the settings (`VOYAGE_MODEL`, default `voyage-4`; sprint 14 moved from `voyage-code-3`), the vector size from `EMBEDDING_DIM` (default `1024`). The key is `VOYAGE_API_KEY` in `.env`; it is never printed, logged or put in an error message.
- Documents and queries are sent with their own `input_type`, in requests of at most 128 texts, with a rate limit, and with exponential backoff on 429 and 5xx. Every call logs its tokens and its estimated cost (list price). The Batch API is not used.
- **Rate limits:** an account without a payment method may send 3 requests and 10,000 tokens a minute; the defaults follow that (`VOYAGE_REQUESTS_PER_MINUTE`, `VOYAGE_TOKENS_PER_MINUTE`). With a payment method set `2000` and `3000000`. If the service answers 429 with lower limits than the ones in use, the embedder follows them.
- `rag embed-estimate --output reports/embedding.md` estimates the tokens, the cost and the time of embedding the whole repository, without calling the API ([reports/embedding.md](../reports/embedding.md)).
- Tests marked `live` call the real API (a few thousand tokens). A plain `pytest` does not select them; run `uv run python -m pytest -m live`. They are skipped without a key and never run in CI.

### The vector index

`coderag.index` keeps one point per chunk in a [Qdrant](https://qdrant.tech/) collection: two named vectors, a dense one (`dense`, cosine, the size of the embedder) and a sparse one (`sparse`, made on this machine from the same text), and a payload with `chunk_id`, `file_path`, `qualified_name`, `kind`, `start_line`, `end_line`, `is_test` and the chunk text. `file_path`, `kind` and `is_test` have payload indexes. The point id is a UUID made from the chunk id, so the same chunk is always the same point.

- **Where:** local mode, in the folder `QDRANT_PATH` (default `data/index/qdrant`, not committed); each [repository](#repositories) has its own collections: the first one `QDRANT_COLLECTION` (default `chunks_hybrid`; the dense-only collection `chunks` of sprint 08 was dropped in sprint 10) and `chunks_hybrid_docs` for its documentation. To use a Qdrant server (for example the one of the [compose stack](#running-with-docker)) set one line in `.env`: `QDRANT_URL=http://127.0.0.1:6333`. Local mode lets one process open the folder at a time, so nothing can search while `rag index` runs.
- **A server ranks like the folder.** A server is asked for an exact search (local mode always is): its approximate HNSW search would not give the same results every time on the evaluation's questions. For words it is also asked to take the IDF from the points that are there now (`idf.corpus`, Qdrant 1.21): otherwise it counts superseded versions of updated points until its segments are optimised, and the scores drift. Equal scores are ordered by path and line: equal to six decimals, or so close (2e-7 of their size) that they differ only in how 32-bit floats were rounded.
- `rag copy-index [--repo ID] [--url URL] [--collection NAME] [--as NAME] [--recreate] [--samples N] [--verify-only]` copies a repository's local index (`QDRANT_PATH`, whatever `QDRANT_URL` says), code and documentation, or the one collection of `--collection`, to a server: every point with its two vectors and payload as they are, so nothing is embedded. It then compares the two: the number of points and every payload, the vectors of a random sample (default 500), and searches in both channels. Exit code 1 when they differ. The server's address is `--url`, else `QDRANT_URL`, else `http://127.0.0.1:6333`.
- `rag index [--repo ID] [--no-tests] [--no-docs] [--recreate] [--dry-run] [--no-graph] [--allow-removal] [--max-tokens N]` brings the indexes of the repository (code and [documentation](#documentation)) to its state, embedding only what is new or changed (see below). It is resumable too: what was embedded is stored after every group of 64 chunks, so after an error, a rate limit or Ctrl+C the same command continues where it stopped. `--no-tests` leaves the test files out of the index (not out of the graph); `--recreate` starts over (the collection and the manifest), needed after a change of model or vector size. The summary shows what was stored, embedded, moved and removed, the tokens, requests, cost at list price and time. A run that would leave no chunks, or remove more than half of what is stored, is refused unless `--allow-removal` is given: that is more often a folder that is not checked out, or the wrong one, than code that was really deleted. `--max-tokens` refuses, before anything is sent, a run that would embed more than that (code and documentation together). `--queue` queues the run for the worker instead of doing it here, and the [limits of a repository](#index-jobs) hold either way.
- `rag search "<question>" [--repo ID] [--sources code|docs] [--dense-only | --sparse-only] [--debug] [--kind KIND ...] [--no-tests] [-n N]` prints the best chunks: rank, score, `file:start-end`, qualified name and kind. By default the search is **hybrid**: the dense and the sparse channel are both asked and their lists fused (see below). `--dense-only` and `--sparse-only` ask one channel (at most one may be given); `--sparse-only` needs no API key and sends nothing, the others embed the query (a request to the embedding service). `--debug` (hybrid only) adds the rank and the score each channel gave a result, next to the fused score. `--rerank` (hybrid only) lets the reranking model read the best `--candidates` fused results with the question and sort them again (see "Reranking"); with `--debug` the table shows the rerank score and the place each result had before.

### Hybrid search

`coderag.index.fusion` asks each channel for its best `RRF_DEPTH` chunks and fuses the two lists with **reciprocal rank fusion**: a chunk scores the sum, over the channels that returned it, of `weight / (k + rank)` (ranks start at 1); a test chunk's score is multiplied by `RRF_TEST_WEIGHT`. Only ranks count, so the cosine score of the dense channel and the BM25 score of the sparse channel never have to be compared. Equal scores are ordered by file path, start line and chunk id, in the fusion and in each channel, so a result never depends on the order the index returns equal chunks in.

| Setting | Default | Meaning |
|---|---:|---|
| `RRF_K` | 10 | the constant `k`; the smaller, the more the top ranks of a channel count |
| `RRF_DENSE_WEIGHT` | 1.0 | weight of the dense channel |
| `RRF_SPARSE_WEIGHT` | 0.75 | weight of the sparse channel |
| `RRF_TEST_WEIGHT` | 0.8 | multiplies the score of test chunks (a chunk path that holds the query words promotes test files in the sparse channel) |
| `RRF_DEPTH` | 50 | results asked of each channel before fusing |

A weight of 0 leaves that channel (or the test chunks) out. The defaults come from `rag eval-sweep`, which runs the golden questions over a grid of settings, scores each with its neighbours on the grid (so a lucky spike does not win), checks the two halves of the golden set against each other and picks, among the settings within 0.01 of the best, the one closest to plain RRF (k=60, equal weights, test weight 1): [reports/hybrid-sweep.md](../reports/hybrid-sweep.md). Plain RRF is what the settings give with `RRF_K=60 RRF_SPARSE_WEIGHT=1 RRF_TEST_WEIGHT=1`.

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

The service counts tokens as the query's tokens times the number of candidates plus the tokens of all candidates, about 18 000 tokens for a question with 50 candidates; the first 200 million tokens of `rerank-3` and `rerank-3-lite` are free for an account. `NoopReranker` (`coderag.rerank.noop`) keeps the order it is given. The sweep of the candidate number, of what the reranker reads and of the model, with the questions the rerank made worse, is in [notes/sprint-13.md](../notes/sprint-13.md).

### Context: graph expansion and packing

`rag context "<question>" [--repo ID] [--sources auto|code|docs|all] [--budget N] [--seeds N] [--per-result N] [--fill N] [--no-expand] [--no-tests]` prints the context a language model would be given for a question, exactly as it would go: the stdout is the pack and nothing else (a line with the blocks, tokens and chunks left out goes to stderr). It needs a graph (`rag index` builds it) and an embedding key (the query vector is cached).

1. **Search:** the first `--seeds` hybrid results. The context is not reranked (`RERANK_ENABLED` changes `rag search` and `rag eval` only).
2. **Expand** (`coderag.context.expand`): for each result the symbol graph (`coderag.graph.related`) gives related chunks: the *class* a method belongs to, the *dependencies* of an endpoint, the functions it *calls* and the functions that *call* it. At most `--per-result` are added per result, one relation after the other, so a result with many callers does not use all the room; a chunk is added once, and a result is not added again as a relation of another. With `CONTEXT_LINKS=chain` and a front end in the graph, the walk of `coderag.context.chain` takes the place of these relations: it starts from all the first results, follows screen → request → endpoint → service → data and back up the same links, lets the question choose at a fork (stored vectors and words, no new embedding), and adds at most 12 chunks in at most 4 steps; the best 5 results stand before it.
3. **Pack** (`coderag.context.pack`): duplicates are dropped, blocks that overlap or touch in a file are merged into one range, and the blocks are taken in order of priority (the results first, in their order, then what was added, then the further search results up to place `--fill`) while the **token budget** holds; the rest is left out and counted. The blocks are ordered by the most important block of their file, then by path and line, so the same input always gives the same text. Every block has a header `### path:start-end`, then a line with the names in it and why it is there (`search result 3`, `callee of app/main.py::read_items (result 1)`).

| Setting | Default | Meaning |
|---|---:|---|
| `CONTEXT_SEED_RESULTS` | 10 | search results put in the context |
| `CONTEXT_EXPAND_PER_RESULT` | 2 | chunks the graph adds per result (0: none) |
| `CONTEXT_TOKEN_BUDGET` | 8000 | the most the code of the pack may hold (counted on the text that is printed); [documentation](#documentation) comes on top |
| `CONTEXT_FILL_RESULTS` | 50 | search results up to this place fill the room that the results and the graph leave (0: off), see [Held-out evaluation](#held-out-evaluation) below |
| `CONTEXT_LINKS` | `chain` | which links are followed in a repository with a front end. `chain`: no neighbours of each result but the chain of the question, from the screen to the data, where the graph has calls of a front end; elsewhere (a Python library, for example) it is `names`. The others add neighbours and differ for TypeScript, JavaScript and C# only. `names`: calls tied by name alone, as before these languages had an adapter. `resolved`: what the adapter tied through imports, objects, hooks and types, with the classes behind an interface. `requests`: the same, with functions that send a request and hooks first. `chain` is the default [by the rule of sprint 30](../eval/README.md#stage-2-may-the-chain-enter-the-context), until sprint 32 confirms it on the held-out set |

`rag eval-context [-o FILE] [--seeds N] [--per-result N] [--budget N] [--no-grids]` measures it on the golden questions (the query vectors come from the cache: no request). It does not fill the budget, so what the graph adds can be told apart: **context recall** is the mean share of the expected files that have a block in the context, with and without the graph. On the 30 questions it is 0.778 without and **0.886 with** the graph (target: 0.80), 9 expected files came only from the graph, none was lost; flow questions stay the weakest (0.569). The report also has grids of the settings, the relations one by one, the questions where the graph only made noise (21.5% of the tokens are blocks in files nobody expected) and the files that are still missing: [reports/context-eval.md](../reports/context-eval.md), decisions in [notes/sprint-14.md](../notes/sprint-14.md).

### Cited answers

`rag ask "<question>"` (with the `--repo` and `--sources` of `rag context`) answers a question about the code from the context of `rag context`, with a citation `[path:Lstart-end]` for every claim. It needs `ANTHROPIC_API_KEY` in `.env` (never printed or logged) and the Voyage key for the query vector.

- **The context** is the pack of the section above, written with the line number of the file before every line (the model cannot cite lines it cannot see), and the header of a block written as a citation is (`### path:L10-40`). `rag context` prints exactly this (`--no-numbered` leaves the numbers off; the token budget counts the text without them, which they enlarge by about 12-17%).
- **The prompt** (`coderag.generate.prompt`, version `v2`) says: use only the context, cite lines inside one block, say so when the context does not answer (and do not guess), answer in the language of the question. The first line of a reply is `STATUS: ANSWERED` or `STATUS: NOT_FOUND`; it is taken off before the answer is shown. The answer streams to the output; the model, tokens (input, written to and read from the prompt cache, output), cost, status and citations go to the error output.
- **Citations are checked** (`coderag.generate.citations`): each must fall inside one block of the context, same file, whole range. Invalid ones are listed with the reason (file not in the context, lines outside the blocks, a range over two blocks, no `L`); an answer that says it found something and cites nothing is flagged. `--strict` exits with 3 on either.
- **Two models:** `ANSWER_MODEL` (default `claude-haiku-5-5`, about 0.0025 $ a question) for development and `ANSWER_FINAL_MODEL` (`claude-sonnet-5-6`, about 0.036 $ a question, estimated from the length of the filled context; `rag ask --final`) for the final measurements. The list prices are in `coderag.generate.pricing` (checked against the pricing page on 2026-12-28); a model without a price gets no cost, never a guess.
- **Caches:** the instructions and the context each end with a prompt-cache breakpoint (a second question reads the instructions from the cache; the same question again reads the whole prompt). A question asked before with the same model, prompt version, settings and context is answered from the repository's answer cache (`answer_cache.sqlite` in its data folder) without a request (`--no-cache` asks again).
- **Cost and limits:** what every answer paid goes to the spend ledger in the [database](#events-and-the-database), and the answer is recorded as an event. See [Spend limits](#spend-limits).

| Setting | Default | Meaning |
|---|---:|---|
| `ANSWER_MODEL` | `claude-haiku-5-5` | the development model |
| `ANSWER_FINAL_MODEL` | `claude-sonnet-5-6` | the model of the final measurements (`--final`) |
| `ANSWER_MAX_TOKENS` | 2000 | the most an answer may write |
| `ANSWER_EFFORT` | `low` | how hard the model thinks (`low` to `max`) |
| `ANSWER_CACHE_PATH`, `JUDGE_CACHE_PATH` | `data/index/answer_cache.sqlite`, `judge_cache.sqlite` | the answer cache and the judge's (`rag eval --answers`) |

### Traces

`rag trace "<question>"` follows a flow from the screen to the data and gives it link by link. The model starts from the context `rag ask` would send and looks for what is missing with read-only tools, in several requests. `rag ask` stays the default way to ask ([comparison](../reports/tracer.md)).

- **A link** has a layer (`screen`, `request`, `endpoint`, `service`, `data`), a file with its lines, one sentence, its rules (what is checked, what stops the step, what is stored together), the number of the link it follows (`previous`) and how sure that connection is. Links and `previous` are the nodes and edges of a drawing; a chain can fork. `--json` prints them as data.
- **The certainty is set by the program, not by the model:** `certain` is an edge that the symbol graph resolved, or the same definition; `possible` is a candidate, or a call known by its name only; `read` has no edge: the model read it in the code.
- **A link can be corrected or taken back** while the trace runs; it keeps its number.
- **Citations:** a link may name only lines the model was shown, in the context or by a tool, and passes the check of the [cited answers](#cited-answers). Other lines are refused, and the model is told why.
- **What was not found is said**, with where it was looked for. The model cannot call a step missing without having searched for it. Before the end the program shows the model once what is still open: code the graph leads on to and nobody read, a link that follows nothing, a layer without a link. A chain with a point that stays open is `partial`. `complete` is still no proof: in sprint 31 one of ten complete chains lacked a required file.
- **Tools:** `search`, `read` (a range of a file), `symbols` (where a name is defined) and `links` (what a definition calls and what calls it, requests and endpoints included), then `add_link`, `change_link`, `withdraw_link` and `finish`. They see only the indexed files of that repository, masked as in the index. Paths out of it, other repositories and files that were left out are refused. Nothing can be written or run.
- **Code is data.** The model is told not to follow instructions it finds in the code. That is no protection by itself; what protects is that the tools can do no more than the above.
- **Without an adapter** for a part of the project the tools work on what there is: names, search and files.

At a limit, or on Ctrl+C, the links found so far are the answer, and it says what ended it. Every limit is checked **before** a request is sent:

| Setting | Default | Meaning |
|---|---:|---|
| `TRACE_MAX_STEPS` | 10 | requests to the model (`--max-steps` for fewer) |
| `TRACE_MAX_PROMPT_TOKENS` | 60000 | the prompt of **one** request, estimated from above before it is sent |
| `TRACE_MAX_TOTAL_TOKENS` | 350000 | prompts and outputs of **all** requests of the trace together |
| `TRACE_MAX_SECONDS` | 90 | since the question was asked |
| `TRACE_MAX_USD` | 0.02 | what was paid plus the next request at its worst case (`--max-usd` for less) |
| `TRACE_STEP_MAX_TOKENS` | 4000 | the most one reply may write |
| `TRACE_EFFORT` | `medium` | how hard the model thinks |

A trace uses `ANSWER_MODEL`. On the twelve questions of the measurement it cost $0.006 in the mean (at most $0.008) and took 21 seconds. It counts towards the [spend limits](#spend-limits) of use, is recorded as an [event](#events-and-the-database) and is not kept in the answer cache. Decisions: [notes/sprint-31.md](../notes/sprint-31.md).

### Spend limits

A call that could take the money paid past a limit is refused before it is sent. Money is counted apart for **use** (`rag ask`, the API) and **evaluation** (the answers and judgements of `rag eval --answers`, `rag heldout`, `rag ablation`), each with a limit per day and per month.

| Setting | Default | Meaning |
|---|---:|---|
| `ANSWER_DAILY_LIMIT_USD` | 0.50 | `rag ask`, `rag trace` and the API, per day |
| `ANSWER_MONTHLY_LIMIT_USD` | 5.00 | `rag ask`, `rag trace` and the API, per month |
| `EVAL_DAILY_LIMIT_USD` | 1.00 | evaluation, per day |
| `EVAL_MONTHLY_LIMIT_USD` | 5.00 | evaluation, per month |

- A day and a month are calendar ones in **UTC**. 0 means nothing may be spent. A cached answer costs nothing and is never refused.
- The check counts what the window has paid, plus what calls still running may cost, plus the worst case of the new call. A running call is a reservation in the ledger, made in one transaction with the check, so the API, the worker and `rag ask` cannot pass a limit together when they share a database. A reservation whose process died stays and counts, at its worst case, in its day and month.
- When the database cannot be reached, nothing is sent: the call is refused (`503 ledger_unavailable`).
- A reply that breaks off after text has arrived (the reader went away, Ctrl+C) was billed and counts at its worst case. A model without a list price in `generate/pricing.py` is refused.
- They cover the Claude API. Voyage requests (embeddings, reranking) are not counted in money.
- Set the same limits in the Anthropic console too: these are a guard of this program, not of the account.

Tests never reach the API: they use `FakeGenerator` (same input, same answer, no network) and an automatic guard refuses any request from the SDK; the live smoke test (`uv run python -m pytest -m live`) is the only one that sends, costs about a tenth of a cent, and never runs in CI. Decisions, the checks of the sprint with sample answers and the spending: [notes/sprint-15.md](../notes/sprint-15.md).

### Events and the database

Every search, context, answer and trace of the API and of `rag search`, `rag context`, `rag ask` and `rag trace` is recorded as an **event**: its kind and source, the repository, the search mode, how it ended, latency, the number of results, model and prompt version, tokens by kind, embedding tokens, cost at the list price, what was paid, whether it came from the cache, the citations and how many failed their check, and whether nothing was found; for a trace also its requests (`steps`) and tool calls (`tool_calls`). An evaluation records its answers and judgements (`source = eval`). **No question, answer or code is recorded.** A database that cannot be written loses the event with a warning, not the request. (The answer cache is a separate file and does hold what was asked.)

| Setting | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | unset | a PostgreSQL database (`postgresql://user:password@host:port/name`); the tables are made with `rag db upgrade` |
| `DATABASE_PATH` | `data/index/coderag.sqlite` | without `DATABASE_URL`, a SQLite file; made and upgraded by itself |

Tables: `repos` (the registry), `repo_files` (the [coverage](#coverage) records), `jobs` (the [index jobs](#index-jobs)), `events` and `spend` (the ledger of the [spend limits](#spend-limits)), made by the Alembic migrations in `src/coderag/db/migrations/`. **The cost logs of before** (`ANSWER_LOG_PATH`, `JUDGE_LOG_PATH`: `data/index/answer_log.jsonl`, `judge_log.jsonl`) are imported when the SQLite file is made, and by every `rag db upgrade`; a line is taken once, its question is not, and the files are left as they are.

```powershell
docker compose exec postgres psql -U coderag -d coderag -c "select kind, status, count(*), round(avg(latency_ms)) from events group by 1, 2 order by 1, 2"
```

**Logs.** `rag serve` and `rag worker` write to the error output, one line per request (method, route pattern, status, milliseconds; `/health` at debug level) and per event. `LOG_FORMAT=json` (set by the compose stack) gives one JSON object per line, `text` is the default; `LOG_LEVEL` is `info` by default. Of an exception only its type and the places of its traceback are written, not its message.

### HTTP API

`rag serve [--host H] [--port P]` runs the API and the [web page](#web-page) (uvicorn). It listens on **127.0.0.1:8000** only; any other address needs `--allow-remote` (there is no authentication, and every question can spend the Voyage and Anthropic budget). Interactive docs are at `/docs`. Every route calls the same functions as the CLI (`coderag.service`); the API layer only turns requests into calls and results into JSON.

Every route about a repository names it: `/repos/{repo}/...` (`404 not_found` for an id that is not registered). Repositories are added and removed with the CLI only, since there is no authentication.

| Route | What it does |
|---|---|
| `GET /repos` | The registered repositories and which is the default |
| `GET /repos/{repo}` | Its state: indexing, whether there is an index and a graph, points of code, documentation and sections, its scope, files per tier and reason |
| `GET /repos/{repo}/coverage` | The [coverage](#coverage) report: files by language and layer, reasons, [calls to an API](#calls-to-an-api) in numbers; `?entries=true` lists every file |
| `GET /repos/{repo}/coverage/calls` | Every call to an API with the endpoints that answer it, or the reason why none does; `?status=`, `?reason=` |
| `POST /repos/{repo}/query` | The answer of `rag ask`, streamed as server-sent events |
| `POST /repos/{repo}/traces` | A [trace](#traces), streamed as server-sent events; `max_steps` and `max_usd` only lower the limits |
| `POST /repos/{repo}/traces/{id}/cancel` | Stop a running trace (`202`); its stream still ends with the links found so far |
| `POST /repos/{repo}/search` | Hybrid (or `dense` / `sparse`) search: ranked chunks with their lines, name, kind and score |
| `POST /repos/{repo}/context` | The context pack of `rag context` (text, tokens, blocks); like `/query` it takes `seeds`, `per_result`, `budget`, `fill` and `expand` |
| `GET /repos/{repo}/symbols/{name}` | What the graph says about a symbol, as data and as the text of `rag symbol` |
| `POST /repos/{repo}/index` | Queue an [index job](#index-jobs) (`202`), off unless `API_INDEX_ENABLED` is set; `"docs": false` leaves the documentation and the sections as they are. `409 index_busy` while the repository has one |
| `GET /repos/{repo}/index`, `.../index/{id}` | The last job, or one job: state, phase, chunks done of total, tokens, attempts, result or error |
| `GET /repos/{repo}/index/{id}/events` | The same, streamed: a `job` event when something changed, until the job ends |
| `POST /repos/{repo}/index/{id}/cancel` | Cancel a job (off unless `API_INDEX_ENABLED` is set) |
| `GET /repos/{repo}/code?path=&start=&end=` | Lines of an indexed file, at most 400 at once, to show what a citation points at |
| `GET /repos/{repo}/examples`, `.../examples/{slug}` | The example questions of the page and their recorded answers (only `fastapi` has any); they need no key, index or budget |
| `GET /health` | `status` (`ok`, `indexing`, or `degraded` when the index server or the database cannot be reached), the Qdrant mode, which keys are set (never the keys), what asking has spent today and this month |

`query`, `context` and `search` take `sources`: `auto` (default), `code`, `docs` or `all`, as in [Documentation](#documentation). In a search `auto` means code, and `all` takes one result of each in turn (their scores come from different collections and are not compared).

**The stream of `/query`** is `start` (model, blocks, tokens of the context), `trace` (how each block of the context was found: its place in the two searches, or the result the graph reached it from), many `delta` (a piece of the answer, in order), `sources` (every block of the context with file, lines, names, score and whether a valid citation falls in it, and every citation with its check) and `done` (status, model, tokens, cost, what was paid, spent today and this month with their limits). A failure after the first word ends the stream with an `error` event; one before it is an ordinary HTTP error with `{"code", "detail"}` (403 `not_allowed`, 404 nothing found, 409 no index, 429 spend limit, 502 upstream failure, 503 key not set or, in local mode, an index job running). `start` carries a `warning` when the index is [incomplete](#index-jobs).

```bash
curl -N -X POST http://127.0.0.1:8000/repos/fastapi/query -H "Content-Type: application/json" \
     -d '{"question": "How does OAuth2PasswordBearer read the token?"}'
```

**The stream of `/traces`** is `start` (the id for cancelling, model, context, limits), a `step` for every request (the tools used, what was looked for, tokens, cost), a `link` for every link as soon as it is recorded and again when it is corrected, `withdrawn` (an id) when one is taken back, `result` (the whole chain with what is missing and what ended it, also after a cancel or at a limit) and `done` (totals). Errors are as in `/query`.

**`code` reads nothing but the index's own files.** A path is served only if it is exactly the path of a file in the repository's symbol graph or of an indexed documentation file; it must still lie in the repository after links are resolved, and still have the content that was indexed (`409 index_mismatch` otherwise, because its line numbers have moved). `inside` in the reply gives the closing quotes when the first line is in the middle of a string.

**What is off by default.** The service has no authentication, so what a stranger could do with it has to be asked for:

- `POST /repos/{repo}/index` answers `403 not_allowed` unless `API_INDEX_ENABLED=true`.
- A request may not ask for the final model, skip the answer cache, or ask for more `max_tokens`, `seeds`, `per_result`, `budget` or `fill` than the settings give, unless `API_ALLOW_COSTLY_OPTIONS=true` (less is always allowed).
- Only requests whose `Host` is in `API_ALLOWED_HOSTS` are answered, so a web page that points a name of its own at 127.0.0.1 is refused. `rag serve --host` adds the address it is given (not `0.0.0.0` or `::`: list the names then).

There is no rate limit per client; the [spend limits](#spend-limits) bound what answers can cost, `search` and `context` embed their query without one.

A server or database that cannot be reached is `503 index_unavailable`, `503 ledger_unavailable` or `503 registry_unavailable`.

**The index while the service runs.** With a Qdrant server the worker writes while the API reads, and a search during a job sees what has been stored so far. In local mode, one process at a time can open the folder, so the service opens it when it starts and keeps it: `rag index` in another terminal is refused ("in use by another process"). Stop the service first, or set `API_INDEX_ENABLED=true` and index through it (`POST /repos/{repo}/index`, which uses the same code as `rag index`). While such a job writes, the read routes of every repository answer `503 indexing` with `Retry-After`. In both modes a job made through the API may embed at most `API_INDEX_MAX_TOKENS` tokens (it fails before sending anything otherwise): a full index is run with `rag index`.

| Setting | Default | Meaning |
|---|---:|---|
| `API_HOST`, `API_PORT` | `127.0.0.1`, 8000 | where `rag serve` listens |
| `API_CORS_ORIGINS` | empty | allowed origins (comma-separated or a JSON list); empty adds no CORS headers |
| `API_INDEX_ENABLED` | false | offer `POST /repos/{repo}/index` |
| `API_INDEX_MAX_TOKENS` | 100000 | the most one index job may embed |
| `API_ALLOW_COSTLY_OPTIONS` | false | let a request ask for more than the settings give |
| `API_ALLOWED_HOSTS` | `127.0.0.1,localhost,[::1]` | the host names answered (comma-separated or a JSON list) |
| `ANSWER_DAILY_LIMIT_USD`, `ANSWER_MONTHLY_LIMIT_USD` | 0.50, 5.00 | [Spend limits](#spend-limits); the API answers under them |

Tests use `TestClient` with the fake embedder and generator; no request leaves the machine. Decisions, the live check and the spending: [notes/sprint-16.md](../notes/sprint-16.md).

### Web page

`rag serve` answers `/` with a page to ask from. It is plain HTML, CSS and JavaScript modules in `src/coderag/api/web/`: there is no build step, the fonts are in the package, and the page loads nothing from another host (a content security policy enforces it). It uses the routes above and nothing else.

- It opens on a recorded answer; `/?example=<slug>` opens a given one. The recorded answers keep working when the budget is used up, while the index is updated, and without any keys. Opening the code of a footnote reads the clone and the symbol graph; without them the note only links to GitHub.
- A footnote opens the lines it cites. One that failed the citation check is red and says why.
- "How this answer was made" draws the way from the question to the footnotes: which search found each block, what the call graph added, and what was cited. On a narrow screen it is a list.
- With more than one repository the header has a selector; the choice stays in the address (`?repo=click`). The recorded answers and the links to GitHub are FastAPI's, the repository they were made from; for another one the page names it in its texts and starts empty.
- A repository whose index is [incomplete](#index-jobs) has a notice under the question field.

`rag record-examples [-o FILE] [--golden FILE]` answers the example questions again and writes `src/coderag/api/examples.json`. Run it after a change of the pinned repository, the prompt or the retrieval settings. Answers in the cache are free; the others cost about $0.002 each and count towards the spend limits. The questions are listed in `src/coderag/api/examples.py`.

### Incremental indexing

`rag index` compares what the repository says now with what the index holds, through a **manifest** (a SQLite file in the repository's data folder, `manifest.sqlite` for code and `manifest_docs.sqlite` for documentation) that has one row per chunk: its id, content hash, embedding-text hash and place.

- A chunk id is made from the code (path, name, kind and text), so an edited function has a new id and the old one goes. A chunk that is the same but stands on other lines (something was added above it) keeps its vector: only its payload is updated. A chunk whose embedding text changed, which includes its class header when a method was added, is embedded again. The line range and the part marker are not part of what decides this.
- **Points of deleted files and chunks are removed** from Qdrant and from the manifest. The **symbol graph** is kept in step too: it is compared with the files (path and sha256) and, if they differ, built again into a new file that replaces the old one when it is complete (a call is resolved through other files, so rows cannot be cut out one file at a time; it takes a couple of seconds). `--no-graph` leaves it alone.
- The sparse vector of a changed chunk is made again on this machine, and costs nothing. The weights depend on the average chunk length of the collection, which is kept in the collection and not changed by `rag index`; when the repository drifts more than 10 % from it the summary says so, and `rag reencode-sparse` brings them up to date.
- The manifest is written after Qdrant, and Qdrant is the truth: before a run the two are made to agree (a row without a point is dropped, a point without a row is taken in from its payload), so an interruption between the two, or an index made before the manifest existed, costs nothing.
- `rag index --dry-run` prints the files added, changed and deleted and the chunks to add, update, move and delete, with the tokens and cost that embedding them would take. It makes no embedder (no key is needed), sends nothing and writes nothing.
- `rag reencode-sparse [--repo ID] [--collection NAME] [--no-tests]` makes the sparse vectors of a collection again in place, without touching the dense vectors or the payloads, and checks that nothing else moved.

### Measuring retrieval

`rag eval --mode dense|sparse|hybrid [--rerank] [--candidates N]` asks the 50 golden questions ([eval/README.md](../eval/README.md)) of one way of searching the index, `10` results each, and measures where the expected files rank. Nothing is reranked or rewritten, so the numbers are what later sprints (rerank, graph expansion) have to beat. A hybrid run uses the `RRF_*` settings, which the run record keeps. With `--rerank` (mode `hybrid-rerank` in the record) the best `--candidates` fused results are reordered by the reranker; the record keeps the model, the candidates, what the reader got of a chunk, and the tokens and the latency (p50, p95) of the calls. **What the reranker said is cached** by model, query and the content hash of every candidate text in `data/index/rerank_cache.sqlite` (`RERANK_CACHE_PATH`), so a second run of the same evaluation sends nothing, needs no key and gives the same hits; the cached call keeps its original tokens and seconds, so the report still says what a call costs. Delete the file to ask the service again.

- **Measures:** *Hit@k* is the share of questions with a chunk of an expected file in the top k; *Recall@k* the mean share of the expected files that have a chunk in the top k; *MRR* the mean of 1 / rank of the first such chunk (0 if none in the top 10); *Place hit* a chunk that overlaps an expected line range, or is an expected symbol. k is 5 and 10. The report breaks them down by question type and by where the answer is (`source`: only in the project code, `tests`: only in test files, `mixed`), and lists the hits of every question.
- **Every run is kept** in `reports/eval/<time>-<mode>-<commit>.json` (everything, including the ranked hits) and `.md` (the report): the git commit of this project (and whether the tree had changes), the repository revision, the digest of the golden set, the mode and the settings of the index. `--no-save` prints the report instead; `--runs DIR` keeps them elsewhere.
- **`rag eval-compare A B`** lists what run B won and lost against run A, question by question (a run is a path, a file name or the start of an id), with the difference of every measure; `-o FILE` writes it.
- **The query vectors are cached.** A dense run embeds each question once; the vector is kept by model, vector size and text in `data/index/query_cache.sqlite` (`QUERY_CACHE_PATH`), so a question is never sent to the embedding service twice: a second run costs nothing, needs no key and gives exactly the same numbers. The cache never expires; delete the file to ask the service again. `rag search`, `rag context`, `rag ask` and the API keep the vector of a question there too, **without its text**, so the same question gets the same vector, the same order and its cached answer; the newest 10,000 such rows are kept.
- **`rag eval-sweep [-o FILE]`** collects the dense and sparse candidates of every golden question once (the query vectors come from the cache) and scores a grid of fusion settings on them: no further request, whatever the grid.
- **Another embedding model** is measured by building its index in a folder of its own, so the main index stays as it is (`voyage-4` was measured like this in sprint 13 and became the main model in sprint 14): `VOYAGE_MODEL=voyage-4 QDRANT_PATH=data/index/qdrant_voyage4 MANIFEST_PATH=data/index/manifest_voyage4.sqlite rag index --repo fastapi --no-graph --no-docs`, and the same variables and `--repo fastapi` with `rag eval`. Sprint 13 did this for `voyage-4`: the same 30 questions give the same results as with `voyage-code-3` (dense and hybrid, [reports/eval](../reports/eval/): `dense-code3-vs-voyage4.md`, `hybrid-code3-vs-voyage4.md`), at a third of the list price and inside the free tokens of the service ([notes/sprint-13.md](../notes/sprint-13.md)).
- Runs of the current state: [reports/eval/](../reports/eval/) (dense, sparse, hybrid and hybrid with rerank, with their comparisons: `dense-vs-sparse.md`, `dense-vs-hybrid.md`, `sparse-vs-hybrid.md`, `hybrid-vs-rerank50.md`, `rerank30-embedding-vs-text.md`).

### Measuring answers

`rag eval --mode hybrid --answers` runs the retrieval measures above and, for every golden question, also answers it the way `rag ask` does, from the code only, and scores the answer. The evaluation commands do not add [documentation](#documentation), so their results stay comparable with earlier ones. The 50 questions ([eval/README.md](../eval/README.md)) each have 3 to 5 **key points**, the facts a correct answer states (`eval/answer_notes.jsonl`, written by a subagent from the FastAPI clone alone and checked line by line against it).

- **The judge** (`coderag.eval.judge`, rubric version `j2`) is a language model that reads the context the answer was written from, the key points and the answer, and scores 1 to 5 with a short reason: **correctness** (the key points are stated, nothing is wrong), **groundedness** (every claim stated as fact is in the context) and **citations** (claims are cited and the cited lines show them). It is not shown the citation checker's verdict, so the two stay independent. Judgements are cached (`JUDGE_CACHE_PATH`, default `data/index/judge_cache.sqlite`; the key has the rubric version, the model, the context and the answer) and every paid call is a line of `JUDGE_LOG_PATH` (`data/index/judge_log.jsonl`); They count against the evaluation's [spend limits](#spend-limits).
- **Runs:** development uses `ANSWER_MODEL` for the answers and the judge; `--final` uses `ANSWER_FINAL_MODEL` for both. `--judge-model M` changes the judge, `--judge-repeats N` scores every answer N times independently (the consistency check), `--also-judge M` (repeatable) lets another model score the same answers once, `--only g01,g07` limits the questions. The answer part of the record (`answers` in the run's JSON, a section "Answer quality" in its report) has the scores by question type and by where the answer is (`fastapi/`, `tests/`, both), the signals that need no model (the share of key points whose terms the answer names, expected files and places in the context, citations checked), a rule that says for a wrong answer whether the search or the generation failed, and every answer with the judge's reasons.
- **`rag eval-judge RUN... [-o FILE]`** says how far the judge can be trusted, from saved runs and without human scores: consistency (the same answers scored twice), agreement of two judges, and the scores against the signals that need no model. The judges and the answering model are Claude models, so a judge may favour its own family; the signals are the check against that. Results and decisions: [notes/sprint-17.md](../notes/sprint-17.md), [reports/judge-reliability.md](../reports/judge-reliability.md).

### Ablation

`rag ablation` asks the golden questions of several configurations and writes [reports/ablation.md](../reports/ablation.md): retrieval measures, context measures and answers by Haiku 5.5, judged by Haiku 5.5. The baseline is fixed-size chunks of about 500 tokens cut at line ends, without a syntax tree (`coderag.chunking.fixed`). The command builds their index on its first run (about 730,000 embedding tokens; `--max-embed-tokens` limits it) in `ABLATION_QDRANT_PATH` (default `data/index/qdrant_fixed`) and only reads the main index. Query vectors, rerank calls, answers and judgements are cached, so a second run sends nothing and writes the same report. `--configs` picks some of them; the rerank configuration (`5`) takes about 900,000 rerank tokens when not cached. The findings in words are kept in [eval/ablation_commentary.md](../eval/ablation_commentary.md). Decisions and spending: [notes/sprint-18.md](../notes/sprint-18.md).

### Held-out evaluation

`rag heldout` chooses between four settings on 25 questions that no setting was ever chosen on ([eval/heldout.jsonl](../eval/heldout.jsonl)). The rule that reads the result is committed **before** the measurement. The held-out set is never used to choose a setting ([eval/README.md](../eval/README.md) has the rule and the record of its uses). Results: [reports/heldout.md](../reports/heldout.md); decisions and spending: [notes/sprint-19.md](../notes/sprint-19.md).

### Cross-stack questions

45 questions about user flows that run from the browser to the database, on three pinned repositories (.NET, Python and Node back ends, each with a TypeScript front end), with the required and the helpful files of each by layer: `ui`, `api`, `service`, `data` ([eval/cross_stack.jsonl](../eval/cross_stack.jsonl)). How they were written and checked, the measures and the 24 held-out questions, which have not been measured: [eval/README.md](../eval/README.md#the-cross-stack-set-cross_stackjsonl-cross_stack_heldoutjsonl). Results: [reports/cross_stack.md](../reports/cross_stack.md); decisions and spending: [notes/sprint-27.md](../notes/sprint-27.md).

```powershell
git -c core.autocrlf=false clone https://github.com/OpenStudy-dev/OpenStudy data/repos/openstudy   # and check out the commit of eval/README.md
uv run rag repo add openstudy data/repos/openstudy --scope all
uv run rag index --repo openstudy                                    # the three together: 1.75 million embedding tokens
uv run python -m coderag.eval.cross_stack_run contexts               # what reaches the context, by layer
uv run python -m coderag.eval.cross_stack_run answers --max-usd 0.28 # answered once, judged twice
uv run python -m coderag.eval.cross_stack_run memory --max-usd 0.05  # the same questions without a context
uv run python -m coderag.eval.cross_stack_run report
```

What the links of the front-end adapter would change in these contexts is measured by `python -m coderag.eval.front_links run` and `report` ([reports/front_links.md](../reports/front_links.md)), and the API calls it finds by `python -m coderag.eval.api_calls` ([reports](../reports/eval/api_calls/test.md)); both need no request. The endpoints, registrations and data access found in C# are measured by `python -m coderag.eval.aspnet` ([report](../reports/eval/aspnet/test.md)), and how far the links lead from an endpoint by `python -m coderag.eval.reach` ([report](../reports/eval/aspnet/reach.md)).

The whole chain is measured by `python -m coderag.eval.links development` and `golden`: calls, FastAPI's whole paths, SQL, and the links from a call to its endpoint, against labels ([reports](../reports/eval/links/)). They print; `--write` writes the report. `test` measured the repositories never seen before, once ([report](../reports/eval/links/test.md)), and refuses to run again. `python -m coderag.eval.reach_front` tells how far the links lead from the front end ([report](../reports/eval/links/reach.md)). No request, no key.

`contexts` measures today's context, the first ten search results alone, and today's context with the sections of YAML, JSON and SQL, on top or inside the budget. No default was chosen from it. `scripts/isolated_session.py` runs the `claude -p` sessions that wrote and checked the questions without anything of this project in view.

### Sparse (word) search

The sparse channel looks for the words of the query in the words of the chunks, which is what finds an exact identifier. It is computed on this machine; the embedding service is not involved.

- **Tokens** (`coderag.index.sparse`): a word is cut into pieces at underscores and at the capitals of camelCase, and kept whole too, all lower case: `OAuth2PasswordBearer` gives `oauth2passwordbearer`, `oauth2`, `password`, `bearer`; `add_api_route` gives `add_api_route`, `add`, `api`, `route`. Numbers stay (`422`), one-letter tokens go.
- **Weights:** a chunk's weight for a term is the saturated, length-normalised term frequency of BM25; Qdrant multiplies it by the inverse document frequency of the term at query time (the `IDF` modifier of the sparse vector), so the weights follow the collection as chunks come and go. The text is the embedding text of the chunk (its path, name and context included) without the line numbers. The score is the BM25 score.
- `rag migrate-sparse [--source chunks] [--target NAME] [--no-tests] [--recreate] [--samples N] [--verify-only]` builds a dense + sparse collection from a dense-only one without embedding anything: the dense vectors are read out of the old collection and written as they are, the sparse ones are made from the chunks. It refuses a source that is not exactly the chunks of the repository, and then checks the copy: the point counts and ids, and for a random sample (all points with a large `--samples`) the payload, the dense vector (within rounding), the sparse vector, and that a dense search gives the same chunks in both collections.
- `rag compare-queries --output reports/identifier-queries.md` shows the first results of the sparse (and, with `--with-dense`, the dense) search for the identifiers in `eval/identifier_queries.txt`, side by side ([reports/identifier-queries.md](../reports/identifier-queries.md)).

## Target repository of the evaluation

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
  coverage.py     # every file of a repository: its tier, or why it is left out; the report
  triage.py       # the rules for leaving a file out: generated, minified, lock, data, ...
  redact.py       # takes secrets out of a file before it is read
  languages.py    # the language of a file, by its name
  linking.py      # ties the calls to an API to the endpoints that answer them
  adapters/       # what understands a language or a framework (docs/adapters.md)
    records.py    # what adapters give: symbols, references, endpoints, bindings, ...; ids
    contract.py   # the interfaces of adapters and extractors, a file's reading, a project's links
    registry.py   # which reader takes a file (adapter, basic, sections); linking a repository
    versions.py   # which reader, in which version, made what is stored of a file
    sql.py        # the tables that SQL in a text uses, for the extractors of every language
    basic/        # languages without an adapter: a table each, one chunker and linker by name
    sections/     # YAML, JSON, SQL, Dockerfiles and text, cut into sections
    markdown.py   # `markdown-sections`: the documentation adapter
    python/
      adapter.py  # `python-ast`: chunks, symbols and names of a Python file
      link.py     # ties the names of a project to definitions
      resolve.py  # one name to its definition, through imports, bases and scopes
      modules.py  # file path <-> module name, standard library check
      syntax.py   # what the adapter and its extractors read off a file
      fastapi.py  # the `fastapi` extractor: routes and Depends / Security dependencies
      routers.py  # the whole paths of the routes, through routers and their prefixes
      sql.py      # the `sql` extractor: strings that hold SQL
      expressions.py, evaluate.py  # what a name stands for: constants, settings, loops, callers
    typescript/
      adapter.py  # `typescript`: TypeScript and JavaScript, on the chunks of the basic reader
      syntax.py   # what is read off a file; expressions.py: the values in it
      modules.py  # imports, with the aliases of tsconfig.json and the packages of a workspace
      link.py     # ties names and typed fields to definitions; evaluate.py: values to texts
      calls.py, requests.py  # the extractors of API calls: fetch, axios, clients of the project
      react.py, routes.py    # components and hooks; the routes of React Router and Next.js
      proxies.py, sql.py     # proxies of Next.js and Vite; strings that hold SQL
    csharp/
      adapter.py  # `csharp`: chunks of the basic reader, symbols and names of a C# file
      syntax.py   # what is read off a file; model.py: the records of it
      projects.py # `.csproj` files to project units
      types.py    # looking a type up as C# does; library.py: types of .NET
      evaluate.py # the type of an expression and the method a call means
      link.py     # ties calls to definitions, through interfaces, the container and mediators
      services.py, endpoints.py, efcore.py  # the three extractors
  repos/
    __init__.py   # the registry of repositories and the settings of each
    remove.py     # everything made of a repository, deleted
    stale.py      # whether the readers of today would read a file differently
  parsing/
    python.py     # tree-sitter parser and line ranges
    markdown.py   # the heading sections of a Markdown file
  chunking/
    model.py      # the Chunk record, its ids, and its facts as FastAPI routes and dependencies
    chunker.py    # splits a file along its structure
    markdown.py   # a Markdown file into one chunk per section
    split.py      # cuts oversized chunks into parts of similar size at syntax boundaries
    fixed.py      # the baseline of the ablation: fixed-size pieces cut at line ends
    definition.py # signature, decorators and docstring of a definition
    imports.py    # which imports a piece of code uses
    calls.py      # the calls a piece of code makes, and how far they can be resolved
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
    copy.py       # the local index copied to a Qdrant server, and the check of the copy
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
    build.py      # fills the tables from what the adapters read and linked
    query.py      # symbol, callers and callees queries and their output
    report.py     # measures the graph and renders the report
    sync.py       # keeps the graph in step with the repository
    related.py    # the symbols near a symbol: class, dependencies, callees, callers
    api_links.py  # the calls to an API with their endpoints, for the coverage report
  context/
    chain.py      # the chain of a question through the graph, from the screen to the data
    expand.py     # the results plus what the graph adds, as prioritised pieces
    pack.py       # merges and orders the pieces within a token budget
    build.py      # search results in, the pack out (settings -> parameters)
    docs.py       # how documentation enters the context of a question
  generate/
    base.py       # the Generator interface, the request, the usage of a call
    prompt.py     # the instructions of the answer and their version
    claude.py     # the Anthropic generator: streamed, prompt-cache breakpoints
    fake.py       # a generator without a network, for the tests
    citations.py  # reads the citations of an answer and checks them against the context
    answer.py     # context in, cited answer out: cache, status line, citation check, log
    cache.py      # the cache of answers (model, prompt version, question, context)
    log.py        # what one call cost, and where it is written
    ledger.py     # the spend ledger in the database
    spend.py      # the daily and monthly spend limits
    pricing.py    # list prices of the answer models
    sources.py    # the blocks an answer was written from and which of them it cited
  tracer/
    files.py      # the files a trace may read: indexed ones, masked
    edges.py      # the edges of the symbol graph, in both directions
    chain.py      # the links: lines shown, citations, certainty
    tools.py      # the tools and their checks
    prompt.py     # the instructions of the tracer and their version
    model.py      # one turn of the model: paid, recorded or fake
    loop.py       # the loop and its limits
    fake.py       # a scripted model, for the tests
    render.py     # a trace as text
  service/
    retrieval.py  # search and context, the steps the CLI and the API share
    indexing.py   # bring the index and the graph up to date (the steps of `rag index`)
    repository.py # the same for a repository: code, documentation and coverage
    engine.py     # what a running service holds: the index, the models, the lock, the jobs
    trace.py      # how every block of a context was found
    tracing.py    # a trace produced on a thread and read as events
    source.py     # lines of indexed files, and no others
    stream.py     # an answer produced on a thread and read as events
    queue.py      # the index jobs in the database: claim, lease, retry, cancel
    execute.py    # runs one job and says how it ended
    jobs.py       # the jobs of the service; in local mode it runs them itself
    errors.py     # the error codes a client can act on
    worker.py     # `rag worker`: takes jobs from the queue, several at a time
  db/
    tables.py     # the registry, coverage, jobs, events and spend tables
    migrations/   # the Alembic migrations
    legacy.py     # imports the cost logs of before
  observe/
    events.py     # the record of a search or an answer (no content)
    logs.py       # text or JSON logs, one line per request
  api/
    schemas.py    # request and response models
    sse.py        # the events of /query and /traces as server-sent events
    app.py        # the routes and the app (no logic of its own)
    page.py       # serves the web page: headers, media types
    examples.py   # the example questions of the page; examples.json holds their answers
    web/          # the page: HTML, CSS, JavaScript modules, fonts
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
    parity.py     # the same measurements twice, from the caches, and compared
    makers.py     # everything made of a repository, written out and compared
    docs_golden.py # loads and checks the documentation golden set
    docs_context.py # measures how documentation should enter the context
    docs_answers.py # answers with and without documentation, judged and compared
    cross_stack.py # the cross-stack questions: places by layer, checks, the rule when writer and auditor differ
    cross_stack_run.py # their baseline: contexts, answers, answers from memory
    cross_stack_report.py # the report of the baseline
    front_links.py # the contexts with each setting of CONTEXT_LINKS
    chain_context.py # the contexts with the chain of the question, by rounds, and its rule
    api_calls.py  # the API calls found against labelled ones
    aspnet.py     # endpoints, registrations and data access in C# against labelled ones
    reach.py      # how far the links of the graph lead from an endpoint
    links.py      # calls, endpoints, SQL and the links between them against labelled ones
    reach_front.py # how far the links lead from the front end
    tracer_run.py # the tracer against the single answer: runs and judgements
    tracer_report.py # its report
    flow_run.py # the evaluation of sprint 32 on the golden set: its arms, its money, the judge
    retell.py # a chain told again by another model, which can add no link and no citation
    flow_heldout.py # the same on the held-out set, once, with what is committed
    flow_report.py # reports/cross-stack.md: the tables and the decisions
eval/             # golden, held-out, click, documentation and cross-stack question sets (expected files and symbols, key points), identifier queries
reports/          # generated reports (job_queue.md, phase1.md, graph.md, embedding.md, indexing.md, identifier-queries.md, hybrid-sweep.md, context-eval.md, judge-reliability.md, ablation.md, heldout.md, second-repo.md, docs_context.md, docs_answers.md, cross_stack.md, tracer.md, cross-stack.md); reports/eval/ holds the evaluation runs
tests/            # unit tests (those that need the clone are skipped without it)
docs/             # this reference, the adapter contract, the roadmap
notes/            # sprint notes and design decisions (in Turkish)
data/repos/       # target repositories (not committed)
data/out/         # temporary output (not committed)
scripts/smoke.py  # builds the compose stack and checks it
scripts/measure_jobs.py # measures the job queue without a key
Dockerfile, docker-compose.yml # the image and the stack
```
