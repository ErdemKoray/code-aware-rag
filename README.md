# Code-Aware RAG

[![CI](https://github.com/ErdemKoray/code-aware-rag/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ErdemKoray/code-aware-rag/actions/workflows/ci.yml)

Ask questions about a Python codebase and get answers that cite `file:line`. Code is split along its syntax tree instead of every N lines, stored in a vector index and a symbol graph, and answered by Claude from that context only. Several repositories can be kept side by side, and their Markdown documentation is indexed too. Repositories in other languages have [basic support](docs/reference.md#what-is-read). Developed and measured on the [FastAPI](https://github.com/fastapi/fastapi) source (tag `0.143.0`).

## Example

```bash
uv run rag ask "How does OAuth2PasswordBearer read the token from a request?"
```

The first part of a real answer (Claude Haiku 5.5, $0.0022):

```text
`OAuth2PasswordBearer` reads the token from the `Authorization` header in its `__call__` method:

1. It gets the raw header with `request.headers.get("Authorization")` [fastapi/security/oauth2.py:L537].
2. It splits the header into scheme and parameter with `get_authorization_scheme_param` [fastapi/security/oauth2.py:L538]. That helper returns `("", "")` for a missing header. Otherwise it splits on the first space and strips the remainder, so the parameter is the token [fastapi/security/utils.py:L4-7].
3. If the header is missing or the scheme is not `bearer` (compared case-insensitively), it either raises the 401 error when `auto_error` is true, or returns `None` when it is false [fastapi/security/oauth2.py:L539-543].
4. Otherwise it returns the parameter, which is the token [fastapi/security/oauth2.py:L544].
...
[status ANSWERED, stopped on end_turn; 9 citations, 0 invalid]
```

Every citation is checked to lie inside the context the model was given. When the context does not answer the question, the model is told to say so.

## Web page

`rag serve` also serves a page to ask from, at `http://127.0.0.1:8000`. Footnotes open the lines they cite, and every answer shows how its code was found. Six questions come with recorded answers, which cost nothing and need no API key. With more than one repository, the header has a selector.

![The web page: an answer with footnotes, and the cited code in the margin](notes/images/s21-desktop.png)

## How it works

```mermaid
flowchart TB
    subgraph indexing["rag index: when the code changes, only what changed is embedded"]
        repo["Python repository"] --> parser["tree-sitter parser"]
        parser --> chunks["chunks: functions, methods,<br/>classes, module code"]
        chunks --> vectors[("Qdrant<br/>dense + word vectors")]
        chunks --> graphdb[("SQLite symbol graph<br/>imports, calls, inheritance,<br/>routes, Depends")]
    end
    subgraph asking["rag ask and the HTTP API: for every question"]
        question["question"] --> search["hybrid search<br/>(both rankings fused)"]
        search --> expand["add related code:<br/>class, dependencies,<br/>callees, callers"]
        expand --> pack["fill a budget<br/>of 8,000 tokens,<br/>documentation on top"]
        pack --> claude["Claude"]
        claude --> answer["answer with<br/>checked citations"]
    end
    vectors --> search
    graphdb --> expand
```

- **Chunks** are whole functions, methods, classes and module blocks; only oversized ones are cut, at statement boundaries.
- **Hybrid search** fuses meaning (Voyage embeddings) with exact words, so identifiers are not lost.
- **The symbol graph** pulls in code the search did not rank: the class of a method, the dependencies of an endpoint, what a function calls.
- **A reranker** (Voyage) is available with `--rerank` and off by default.
- **Documentation** (Markdown, English) is split by heading section into a collection of its own, so it never changes how code is ranked. A question gets up to 1,500 tokens of it on top of the code (`--sources code` leaves it out; `rag search --sources docs` searches it alone) ([how](docs/reference.md#documentation)).
- **Repositories are kept apart:** each has its own collections, symbol graph and caches, and removing one removes all of them ([how](docs/reference.md#repositories)).

## Results

Retrieval on a hand-built question set; answers by Claude Haiku 5.5 unless noted, scored 1–5 for correctness by a Claude judge against key points checked line by line against the code.

| What was measured | Result | Details |
|---|---|---|
| **Hybrid search** against one channel (30 questions, Hit@10 / MRR) | words only 22/30, 0.52; dense only 26/30, 0.77; **hybrid 28/30, 0.86** | [sprint 12](notes/sprint-12.md) |
| **Symbol graph**: share of the expected files that reach the context (30 questions) | 0.78 without, **0.89 with** | [context report](reports/context-eval.md) |
| **Answer quality** (50 questions) | correctness **3.54** with Sonnet 5.6, 3.42 with Haiku 5.5 (each judged by its own model); under the same judge Sonnet is not better | [sprint 17](notes/sprint-17.md) |
| **Ablation** against fixed-size chunks (50 questions) | fixed-size + dense: MRR 0.72, expected files in context 0.78; this pipeline: **MRR 0.86, 0.90**; correctness 3.42 for both | [ablation](reports/ablation.md) |
| **Held-out** choice of the default (25 questions, rule fixed beforehand) | filling the token budget with more results: **3.98 → 4.30** (+0.32, 95% interval +0.04 to +0.62) | [held-out](reports/heldout.md) |
| **Another repository**, [click](https://github.com/pallets/click) (10 questions, same settings) | hybrid Hit@10 10/10, correctness 3.8–4.0 | [second repository](reports/second-repo.md) |
| **Documentation** (16 installation and architecture questions, FastAPI and click) | documentation search: expected file in the top 5 for **16/16**, MRR 0.94; added on top of the code, correctness on these questions **2.38 → 4.16**, and no worse on the 85 code and held-out questions | [search](reports/docs_context.md), [answers](reports/docs_answers.md) |
| **From the browser to the database** (24 held-out questions about user flows, three repositories with a TypeScript front end and a .NET, Python or Node back end; asked once, rules fixed beforehand) | following the chain from the page to the data brings every required file into the context for **16/24** questions (**10/24** without it; 8 gained, 2 lost, p = 0.055) and raises correctness from 3.94 to **4.31** (+0.38, 95% interval +0.10 to +0.67). It is the default | [evaluation](reports/cross-stack.md), [development questions](reports/chain_context.md) |
| **Following a flow step by step** (`rag trace`, the same 24 questions) | the whole chain is cited, by lines, for **16/24** questions against 6/24 with the single answer. The answers are **not more correct** (4.19 against 4.31, −0.52 to +0.29), for 2.6 times the cost ($0.0072) and a median of 26 s against 7 s | [evaluation](reports/cross-stack.md) |

What the numbers say:

- Splitting along the syntax tree and fusing the two searches **ranks the right code higher**. In the ablation this did not by itself make the answers more correct than with fixed-size chunks.
- What moved answer quality most was **how much relevant code reaches the model**: when an answer is wrong, the usual cause is that the code was not in the context, not the model.

## Limits

- **Settings were chosen on Python code only**, with its Markdown documentation in English. They were tuned on one repository; one other was checked, with 10 questions.
- **Calls to the API are found, and tied to their endpoint where there is an adapter.** On three repositories never seen before, 96% of the calls given were right and 89% of all were found; 1.5% of the links to an endpoint were wrong, but only 78% were found (goal: 90%). Back ends outside FastAPI and ASP.NET (Express, Flask, Spring, handlers of Next.js) have no endpoints, and a file with a secret that cannot be masked is left out.
- **The chain from the page to the data could not be confirmed on unseen questions.** It gained 8 full chains and lost 2 on the held-out set; the rule for "confirmed" asked for p of 0.05 or less and it is 0.055. It stays the default by a second rule, also fixed beforehand. 8 of 24 contexts are still incomplete.
- **The tracer is a mode you choose (`rag trace`), not the default.** It shows the way through the code better than the single answer, but does not explain it better: it leaves out formulas, values and what the page does at the end. 3 of the 21 chains it called complete lacked a required file. That it needs the language adapters is not shown either (16 against 14 full chains without them).
- **C#: the back end is found, measured on common styles only.** In three ASP.NET Core repositories never seen before, all 187 endpoints, 121 service registrations and 166 labelled uses of Entity Framework were found, with none too many. Labels and extractors come from the same model, and rarer styles are not in the sample ([details](eval/README.md#the-c-adapter-labelled-endpoints-registrations-and-data-access-sprint-29)).
- **Other languages have basic support, not measured yet.** Java, Go, Rust, PHP and Ruby are cut at their definitions and tied by name, without imports or types. YAML, JSON, SQL, Dockerfiles and other text are cut into sections that are searched only on request (`--sources sections`).
- **Masking of secrets is a safety net, not a guarantee.** Known key formats and values under telling names are taken out before anything is sent; a secret under a harmless name is not recognised. Repositories read as Python and Markdown only (scope `adapters`) are not masked.
- **The documentation result rests on 16 questions** whose writer was not blind to the project, so it flatters the method.
- **Small samples, no human scoring.** Questions, key points and judgements come from Claude models ([how far the judge can be trusted](reports/judge-reliability.md)).
- **The call graph of Python has no types:** `client.get()` on an instance is not tied to a definition. Route and `Depends` enrichment only helps FastAPI-style code.
- **Citations are checked for place, not for meaning:** a cited range is in the context, but may not support the sentence.
- **The HTTP API has no authentication.** It listens on localhost, keeps indexing and costly options off unless asked, and has no rate limit per client. Do not expose it as it is.
- **A repository has a size limit** (5,000 files, 20 MB, about 2 million embedding tokens), refused before anything is sent; all three can be changed.
- **One process at a time** can open the local index; a [Qdrant server](docs/reference.md#running-with-docker) has no such limit.

## Getting started

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), git, a [Voyage AI](https://www.voyageai.com/) key and an [Anthropic](https://console.anthropic.com/) key.

```bash
git clone https://github.com/ErdemKoray/code-aware-rag
cd code-aware-rag
uv sync
cp .env.example .env    # put VOYAGE_API_KEY and ANTHROPIC_API_KEY in it

git clone https://github.com/fastapi/fastapi data/repos/fastapi
git -C data/repos/fastapi checkout 0.143.0

uv run rag index
```

The first index embeds about 900,000 tokens of code and 240,000 of documentation (a few cents at list price; `--no-docs` leaves the documentation out). The default rate limits suit a Voyage account without a payment method and make that run slow; with one, set `VOYAGE_REQUESTS_PER_MINUTE=2000` and `VOYAGE_TOKENS_PER_MINUTE=3000000`.

```bash
uv run rag search "where are path operations registered?"   # ranked chunks
uv run rag callers add_api_route                            # from the symbol graph
uv run rag ask "How does dependency caching work?"          # cited answer
uv run rag trace "What happens when a user signs in?"       # the flow link by link, for an app with a front end
uv run rag serve                                            # web page and HTTP API on 127.0.0.1:8000
```

Claude spending is capped by default: $0.50 a day and $5 a month for `ask`, `trace` and the API, counted apart from evaluation runs ([spend limits](docs/reference.md#spend-limits)). Another repository is registered and then named with `--repo` ([how](docs/reference.md#repositories)):

```bash
uv run rag repo add click data/repos/click   # reads every text file; --scope adapters: Python and Markdown only
uv run rag index --repo click
uv run rag ask --repo click "What does the version option rely on?"
```

### With Docker

PostgreSQL, a Qdrant server, the API and a worker, on 127.0.0.1 only (Docker Desktop on Windows, or Docker with Compose elsewhere):

```bash
docker compose up -d --build --wait                    # settings and keys from .env
uv run rag copy-index --url http://127.0.0.1:6333      # an existing local index, without embedding again
docker compose run --rm api rag index --max-tokens 0   # the graph and the file records; embeds nothing
```

Indexing can be queued for the worker (`docker compose run --rm api rag index --queue`), which runs several repositories at once, resumes after a crash and can be cancelled ([index jobs](docs/reference.md#index-jobs)). Every search and answer is recorded without its text, and the spend limits are counted in the same database ([Docker](docs/reference.md#running-with-docker), [events](docs/reference.md#events-and-the-database)).

> **Windows Application Control:** if it blocks the launchers in `.venv\Scripts`, run `uv run python -m coderag` instead of `uv run rag`.

## Read more

- [Reference](docs/reference.md): every command and setting, the HTTP API, how each part works, project structure.
- [The adapter contract](docs/adapters.md): what a language or framework adapter gives, and how to write one.
- [Roadmap](docs/roadmap.md): what comes next (in Turkish).
- [reports/](reports/): the generated measurement reports.
- [notes/](notes/): sprint notes with every design decision and its reason (in Turkish).
- [eval/README.md](eval/README.md): the question sets and the rules for using them.

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## License

[MIT](LICENSE)
