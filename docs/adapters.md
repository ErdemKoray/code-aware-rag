# The adapter contract

Version **1.4** · code: `src/coderag/adapters/` · tests every adapter must pass:
`tests/adapter_contract.py`

An adapter is what makes the program understand one language, and the frameworks used in it. This page
says what an adapter gives, in which form, and what it must never do. It is for whoever writes the next
one. The Python adapter (`python-ast`, with the `fastapi` extractor) is the reference.

- [Core and adapter](#core-and-adapter) · [The three layers](#the-three-layers)
- [The parts of an adapter](#the-parts-of-an-adapter)
- [Reading a file](#reading-a-file)
- [Linking a project](#linking-a-project)
- [Records](#records): symbols, references, the four concepts
- [Ids](#ids) · [Confidence and resolution](#confidence-and-resolution) · [Versions](#versions)
- [From a call to its endpoint](#from-a-call-to-its-endpoint): what the linker does with the records
- [When a file changes](#when-a-file-changes)
- [What the contract tests check](#what-the-contract-tests-check)
- [The Python adapter](#the-python-adapter) · [SQL as text](#sql-as-text)
- [The TypeScript adapter](#the-typescript-adapter) · [The C# adapter](#the-c-adapter)
- [Three adapters on paper](#three-adapters-on-paper): ASP.NET, React, Spring
- [What is defined and not used yet](#what-is-defined-and-not-used-yet)

## Core and adapter

| | The core does it, for every language | An adapter adds it |
|---|---|---|
| Files | the walk, `.gitignore`, size limits, tiers, the record of every file | which files it reads (`claims`) |
| Chunks | ids, embedding text, storage, search, context, citations | where a file is cut, names, signatures |
| Symbols | definitions found by their syntax node | exact qualified names, kinds, aliases |
| Calls | edges by name only, and none for a method called on an object | names resolved through imports, bases and scopes |
| Concepts | nothing | endpoints, API calls, bindings, data access |

**Only chunks are required.** A reading that holds nothing but chunks is valid: it can be indexed,
searched and cited, and the graph has a row for the file and nothing else. That is how a language without
an adapter gets its basic support: the readers of the universal core (S26) stand behind the same contract.

### The three layers

In a repository of the scope `all`, every text file goes to the first layer that claims it
(`coderag.adapters.registry.reader_for`):

| Layer | Readers | What they give |
|---|---|---|
| Adapter | `python-ast`, `markdown-sections`, `typescript` (also JavaScript, TSX and JSX), `csharp` | everything the adapter of the language knows |
| Basic | `basic-java`, `basic-go`, `basic-rust`, `basic-php`, `basic-ruby` | chunks at the definitions, symbols, calls and bases tied by name |
| Sections | `yaml-sections`, `json-sections`, `sql-statements`, `dockerfile-stages`, `text-blocks` | chunks of the kind `section`, in a collection of their own |

**An adapter always wins.** Writing one for a language takes its files away from the basic reader; nothing
has to be switched off. In the scope `adapters` only the adapters of Python
and Markdown read. The tables of the basic reader for TypeScript, JavaScript and C# are still used: the adapters take their
chunks from them, and the calls tied by name (`CONTEXT_LINKS=names`).

A basic reader is one table (`Spec` in `adapters/basic/languages.py`): the node types of definitions and
bodies, queries for calls, bases and local names. It follows no import and knows no type. A name leads to
the definition of the same file, else to the only one of the language; with several it stays open. A method
called on an object (`orders.save()`) always stays open: in a sample of a real repository only about half of
the unique names were the method that was meant.

The files these layers never see are listed under [Coverage](reference.md#coverage). Secrets are masked before
any of them reads a file.

## The parts of an adapter

**A language adapter reads a file; extractors recognise frameworks in it.** Exactly one language adapter
reads a file and is the only one that makes its chunks and symbols. Any number of extractors plug into
it, so FastAPI, SQLAlchemy and httpx can be recognised in the same file. An extractor makes facts only.
A new framework is a new extractor in the adapter's list; the adapter itself does not change.

```python
class LanguageAdapter(Protocol):
    name: str  # "python-ast"
    version: int
    contract: str  # the version of this contract it is written for
    language: str  # "python"
    extractors: tuple[Extractor, ...]

    def claims(self, path: str) -> bool: ...
    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading: ...
    def link(self, project: Project) -> Links: ...


class Extractor(Protocol):
    name: str  # "fastapi": the `framework` of its facts
    version: int
    capabilities: frozenset[Concept]  # what it looks for

    def extract(self, file: Any) -> Extraction: ...  # `file`: the adapter's parsed file
    def link(self, linker: Linker) -> Iterable[Fact]: ...  # facts that need several files
```

`capabilities` tells "there is no data access here" from "nobody looked". An extractor never gives a fact
of a concept it does not declare. What an adapter covers is what its extractors cover.

An adapter may also have `grammars` (since 1.1): the names of the packages its grammars come from. Their
installed versions become part of the version that is kept with every file. Two more are optional since 1.2:
`configures(path)` says which configuration files linking needs (`package.json`, `tsconfig.json`), and
`units(readings, configs)` divides the files of the adapter into project units.

No adapter is ever given a file that is known to hold secrets (`.env` and the like).

## Reading a file

`read` looks at **one file** and gives a `FileReading`: chunks, symbols, imports, references, facts, and
`notes`, what the adapter and its extractors want to find again when they link.

- **It is pure.** The same bytes, path and options (`max_chunk_bytes`) give an equal reading. The one thing outside the file
  it may ask is whether another file exists (`ReadOptions.root`; the Markdown adapter needs it for the
  files a page includes). It never reads the content of another file.
- **It never raises because of the content.** Broken syntax, an empty file or bytes that are not UTF-8
  give the best reading there is.
- **It resolves nothing across files.** Names stay as they are written, in a `Ref`.

## Linking a project

`link` ties the names of the readings of one **project unit** to definitions, and gives `Links`: the
imports, references and facts, resolved, and the facts that only several files together show.

**The unit is a project, not a repository.** A name means something inside the package that a
`pyproject.toml`, `package.json` or `.csproj` describes, and a repository can hold several of these.
`Project` has a `root` (relative to the repository, empty for all of it), a `manifest`, its readings and, since
1.2, `configs`: the text of the configuration files the adapter asked for, secrets taken out. The core reads
them, so `link` still opens no file, and a change of one of them builds the graph again. An adapter
without `units` gets all its files as one unit with an empty root. What ties one unit to another (a `fetch` in one, its endpoint in another) is not an adapter's
work but [the linker's](#from-a-call-to-its-endpoint), which reads the records described here.

- **It is deterministic and repeatable.** The same readings, in any order, give equal links. `link` keeps
  nothing between calls and does not change what it is given.
- **Nothing is dropped silently.** Every import, reference and fact of a reading comes out of `link`. A
  name that leads nowhere stays, as a `Ref` whose `resolution` says why.
- **A derived fact names its sources.** A fact that follows from several records carries their ids in
  `derived_from` (a symbol or a fact). When one link of such a chain cannot be resolved, the derived
  fact is still given and the open end stays an unresolved `Ref`. A fact that is written in one place
  has an empty `derived_from`.

Example: `def read(db: SessionDep)` in one file, `SessionDep = Annotated[Session, Depends(get_session)]`
in another. The first file alone shows no dependency. Linking follows the import to the alias and gives
the binding *read requires get_session*, derived from the alias and from the binding written in it.

## Records

All records are frozen dataclasses in `coderag.adapters.records`. Paths are relative to the repository,
`/` separated. Lines are 1-based and inclusive, as in a citation.

### Ref

A name as written, and where it leads.

| Field | |
|---|---|
| `name` | as written: `get_db`, `users.router`, `IUserService` |
| `resolution` | `None` until linked, then one of the list in [Resolution](#confidence-and-resolution) |
| `target` | the id of a symbol; only, and always, when `resolution` is `symbol` |
| `external` | the full name of something outside the repository: `fastapi.Depends` |
| `candidates`, `through` | since 1.3: ids of other definitions that can be meant, and how they were found: `di`, `implementation`, `mediator`, `overload`, `either`, and since 1.4 `provider` |

A call of an interface leads to the method the interface declares (`target`), which is certain; the methods of the
classes behind it are its `candidates`, all of them when there are several. What several Providers of a React context give
are candidates without a `target`: nothing in the code says which of them it is.

### Symbol

| Field | |
|---|---|
| `id` | see [Ids](#ids) |
| `path`, `start_line`, `end_line` | decorators, attributes and annotations included |
| `qualname`, `name` | `AuthController.Register`, `Register` |
| `kind` | `module`, `function`, `method`, `class`, `interface`, `struct`, `enum`, `alias`, `conditional` |
| `signature`, `docstring`, `decorators` | on one line; the text; decorators, attributes or annotations |
| `chunk_id` | the chunk that shows it, if it has one |

Every file of code has one `module` symbol, `<module>`, which owns what is not inside a definition. An
`alias` is a module-level name that stands for a type with facts in it; a `conditional` is a definition
inside an `if` or a `try`.

### Import and Reference

An `Import` is one name that an import statement binds (`name`, `module`, `imported`, `scope`, `line`);
`link` fills `target_path`. A `Reference` is a name (`ref`) used by a symbol (`owner`): a `call`, a
`base` of a class, whose `position` is its place among the bases, or, since 1.2, `passed`: a function handed to
something else by its name (`queryFn: getUsers`). `hint` is what the file itself says
about the name (a parameter, a builtin, ...), in words of the adapter's own.

### Facts

Every fact has:

| Field | |
|---|---|
| `id` | see [Ids](#ids) |
| `location` | `path`, `start_line`, `end_line` of where it is written |
| `owner` | the id of the symbol it is written in |
| `framework` | the name of the extractor that found it |
| `confidence` | `high`, `medium` or `low` |
| `derived_from` | ids of its sources; empty when it is written in one place |

**Endpoint**: something that answers requests.

| Field | |
|---|---|
| `method` | upper case: `GET`, `POST`, ..., `WEBSOCKET`, or `ANY` |
| `path` | a `UrlPath` |
| `handler` | `Ref`: the function that answers |
| `group` | `Ref?`: the router, app or controller it is registered on |
| `prefix_complete` | whether `path` is the whole path; false when a prefix may be added in another file |
| `request_type`, `response_type` | `Ref?`: the type of the body and of the answer |
| `candidates` | since 1.3: other paths of which only one is real |
| `open` | since 1.3: why the path is not known, or not all of it |

One record per HTTP method: `methods=["GET", "POST"]` gives two endpoints. So do two addresses that are both served. An address
that is uncertain is no second endpoint: it is a candidate in the same record.

A route whose prefix stands in another file is given as it is written, with `prefix_complete` false, and once more, derived from that,
for every whole path it is served at. `final_endpoints` (since 1.4) leaves the first out.

**ApiCall**: a request to an endpoint.

| Field | |
|---|---|
| `method` | upper case; `None` when it cannot be read |
| `path` | `UrlPath?`: `None` when the URL is computed |
| `host` | `https://api.example.com` when it is written |
| `base` | `Ref?`: what the call goes through and may add a prefix: an axios instance, a function of the project |
| `client` | `fetch`, `axios`, `httpx`, ... |
| `request_type` | `Ref?`: the type of the body |
| `prefix_complete` | since 1.2: false when a base that the code does not show may stand before the path |
| `open` | since 1.2: why there is no path: `parameter` (the callers say it) or `computed` |
| `candidates` | since 1.4: what the call can ask for instead, an `Address` each: `method`, `path`, `host` and `prefix_complete` |

**One call is one record**, also when it can ask for several addresses: `fetch(id ? "/users/" + id : "/users")`, or a client whose base is
another one on the server. Its own address is the one the browser asks for, else the one that is written first; of a parameter with a
default that is the default. The others are its candidates, and one that says less than another is left out.

A call whose URL needs another file is given twice: as it is written, and derived from that with the whole
path. `final_calls` leaves the first out. A call of a project's own function that sends the request
(`request("/users")`) is derived from the call inside that function, which stays without a path.

**UiUnit** (since 1.2): a definition the user interface is made of: `name` and `role`, `component` or `hook`.

**UiRoute** (since 1.2): an address of the front end: `path`, a `UrlPath`, and `component`, a `Ref?` to what is
shown there.

**Binding**: who supplies what is asked for.

| Field | |
|---|---|
| `role` | `require`: the owner asks for it; `provide`: it is registered as a supplier |
| `key` | `Ref?`: what is asked for or registered: an interface, a type, a token |
| `provider` | `Ref?`: what supplies it: a class, a function |
| `mechanism` | `fastapi.Depends`, `aspnet.services`, `spring.component`, `constructor` |
| `lifetime` | `singleton`, `scoped`, ... when it is written |
| `via` | how it is written, in words of the extractor's own (FastAPI: `default`, `annotated`, ...) |
| `open` | since 1.3: why the key or the provider is not known |

FastAPI names the supplier where it is asked for: `Depends(get_db)` is a `require` with a `provider` and no
`key`. A container works in two halves: a `require` with a `key` in one file, a `provide` that ties the same
`key` to a `provider` in another.

**DataAccess**: a use of a store.

| Field | |
|---|---|
| `operation` | `read`, `write`, `delete`, `declare` or `unknown` |
| `entity` | `Ref?`: the class of what is stored |
| `collection` | the set or table as written: `Users`, `users` |
| `store` | `Ref?`: the context, session or repository it goes through |
| `via` | since 1.3: what kind of use it is, in words of the extractor's own; empty when the store is named here |
| `open`, `candidates` | since 1.3: why there is no entity, and the ids of those it is used with |

`declare` says where a collection is tied to its entity (`DbSet<User> Users`); the code that uses `Users`
is usually in another file and does not name the entity.

**Mount** is not a concept of its own but a helper of the first two: a prefix that applies to everything
on a group (`prefix`, `target`, `group`), such as `include_router(router, prefix="/users")`, `MapGroup("/api")`
or `axios.create({baseURL: "/api"})`.

**Proxy** (since 1.4) is a helper of API calls: something between the browser and the server that sends requests on under another
address, such as the development server of a front end. It counts for the calls of the files beside it and below.

| Field | |
|---|---|
| `prefix` | a `UrlPath`: the paths it takes begin with this |
| `target` | `UrlPath?`: what it puts in the place of the prefix; `None` when that is not known |
| `host` | where it sends them, when that is written |
| `open` | why the target is not known |

### UrlPath

Both ends of a request are compared by `template`, whatever the framework calls its variables.

| Written | `template` | `params` |
|---|---|---|
| `/users/{user_id}` · `{id:int}` · `/users/${id}` | `/users/{}` | `user_id` · `id` · `id` |
| `/files/{path:path}` · `{**path}` · `{*path}` | `/files/{**}` | `path` |
| `items/` | `/items` | |

`raw` keeps the text as written. The template starts with `/` and has no `/` at the end. When the last variable may be missing (`/users/{id?}`,
`{page=1}`), `shorter` (since 1.4) is the template without it: both addresses are served.

## Ids

Ids do not hold line numbers, so code that only moves keeps them.

| Record | Id | Same name or text again |
|---|---|---|
| Symbol | `app/users.py::UserService.create` | `#2`, `#3`, in source order |
| Fact | `endpoint:3f9a0c1d2b4e5f60`: the concept (`endpoint`, `api_call`, `binding`, `data_access`, `mount`, `ui_unit`, `ui_route`, `proxy`), then a hash of path, owner, framework and what the fact says | `-2`, `-3` |
| Chunk | a hash of path, name, kind and text (since S03) | `-2`, `-3` |

An id is unique within a repository. Repositories are kept apart by the store.

## Confidence and resolution

They answer different questions. **Confidence** is about finding the fact:

| | |
|---|---|
| `high` | the syntax itself says so: an attribute, an annotation, a registration call on a known type |
| `medium` | recognised by its spelling; the type behind it was not checked |
| `low` | part of it is unknown: a computed URL, a write that names no entity |

FastAPI's facts are `medium`: `@app.get("/x")` is read without checking what `app` is.

**Resolution** is about where a name leads. `symbol`, `builtin`, `stdlib` and `external` are answers.
The others say why there is none: `instance`, `local`, `variable`, `chained`, `other`, `unknown`, `self`,
`super`, `import`, `expression`, `none` and, since 1.3, `mediator` and `type_parameter` (each explained in `coderag.adapters.records`).

## From a call to its endpoint

`coderag.linking.link_calls` ties the API calls of a repository to its endpoints (S30). It reads ApiCall, Endpoint and Proxy and knows no language,
framework or client, so **an adapter that gives these records is linked without a change there**. A test does that with a language that does not exist.

| Status | When |
|---|---|
| `matched` | the address the browser asks for leads to one endpoint, and every other address of the call to one or to none |
| `ambiguous` | several endpoints fit equally well, or one fits only with a beginning of the path that no other call supports; they stay as candidates |
| `unmatched` | with a reason: `no_endpoints` (no adapter gives endpoints here), `external` (another server), `open` (the path is not known), `method` (the path is there for other methods) or `missing` |

1. The path of a call is sent through the proxies of the nearest folder above its file, the one with the longest prefix.
2. It is compared part by part with those that are served: a fixed part goes before a variable one, `{**}` comes last, upper and lower case are the same. An
   endpoint that takes every path (`/{**}`) shows the page of the front end and answers nothing.
3. When nothing fits, or when the beginning is not known on one side (`prefix_complete` false), up to three parts are taken off the beginning or put before it. That
   counts only when it explains at least two different addresses.
4. A host that is the name of another machine is `external`, unless most of what is asked of it is served here.
5. Endpoints in tests answer only calls of tests.

What an adapter should therefore say honestly: `prefix_complete`, on both sides; `None` for a method or a path it cannot read; `host` when it is written.

The [graph](#what-is-defined-and-not-used-yet) keeps the result, and `rag repo coverage` and `GET /repos/{repo}/coverage` [show it](reference.md#calls-to-an-api). The linker has a
version of its own; a graph made with another one is built again by the next `rag index`, which costs no tokens. Contexts do not follow these links yet.

## Versions

- **The contract** has `MAJOR.MINOR`. A new optional field, kind or concept raises MINOR. Removing or
  renaming something, or changing what it means, raises MAJOR. An adapter names the version it was
  written for; another MAJOR is refused.
- **An adapter and an extractor** have a whole number each. It goes up when the same file gives another
  reading or other links than before.

**The versions are kept with every file** (S26), in the manifests and in the graph: reader, extractors,
grammar packages, chunk size and, in the scope `all`, the rules for masking and for leaving files out. When
one of them is another now, searches, answers and `GET /repos/{repo}` say that the index is **stale**, and the
next `rag index` reads those files again. It is never done by itself, because it can cost embedding tokens.

## When a file changes

`read` depends on one file and `link` on all of them, and that decides what has to be done again:

1. **Read the files that changed.** A reading stays valid while the content of its file, the read
   options and the versions of the contract, the adapter and its extractors stay the same. For a reader
   that asks for other files (`ReadOptions.root`), also while the same files exist.
2. **Link the whole project unit again**, from the old and the new readings. Units none of whose files
   changed are left alone.
3. **Compare the records by id.** What is new is added, what is gone is removed, and what has the same
   id with another content (a `Ref` that leads elsewhere now, other lines) is replaced.

**Why not only what pointed into the changed file?** The records that point there can be found: by
`Ref.target` and, for derived facts, through `derived_from`. But a change also affects records that point
nowhere yet. A new function can be what an unresolved `Ref` was waiting for, a new re-export can lead an
import elsewhere, and a new base class can supply an inherited method. None of these has an edge to the
changed file to be found by. Linking is the cheap part (the numbers are in
[notes/sprint-25.md](../notes/sprint-25.md)), so it is done whole, and is right by construction: the
contract tests check that linking after a change equals linking from nothing.

Today the graph is built again as a whole, read and link, when any file differs (`coderag.graph.sync`), and
only the embedding is incremental. Keeping readings between runs is an optimisation the contract allows
and nothing needs yet.

## What the contract tests check

`AdapterContract` in `tests/adapter_contract.py` is a set of tests that every adapter inherits, with a
small sample project of its own:

- the declaration: names, versions, a contract version that is understood;
- **chunks**: the text is exactly the lines it names (citations rest on this), every line with content is
  in one chunk, the size limit, unique ids, ids that survive moved lines;
- **reading**: deterministic, and never an error: empty, broken, not UTF-8, Windows line ends;
- **symbols and references**: ids, spans, owners that exist;
- **facts**: only of declared concepts, every declared concept shown by the sample, a location inside the
  file and inside the owner, ids that survive moved lines;
- **linking**: the same result twice, from a new adapter and from readings in another order; the readings
  are not changed; nothing is dropped; every `Ref` has a resolution and every target exists; a derived
  fact names sources that exist, also when the end of the chain is not resolved;
- **change**: linking after one file changed equals linking everything from nothing.

## The Python adapter

`python-ast`, in `src/coderag/adapters/python/`, with the extractors `fastapi` and `sql` ([SQL as text](#sql-as-text)). Three things are found only when a project is linked: where
absolute imports start, the whole paths of routes and the tables that SQL uses.

**Where absolute imports start (S30).** The code of `backend/` imports `app.main` and means `backend/app/main.py`. For each file the folder above it is
taken that explains most absolute imports of the code below that folder; the root of the repository is one of them and wins a tie. A second folder counts when at least
three files need it. An import that leads nowhere stays an external name.

**The whole path of a route (S30).** Its file shows only the end of it, so a route has two records: as it is written, and derived from that with each whole path it has.

| Followed | |
|---|---|
| Prefixes | `APIRouter(prefix=...)`, `include_router(router, prefix=...)` on any number of levels, `mount("/admin", app)` |
| Values | constants of any file, `+` and f-strings, settings with a default (`api_prefix: str = "/api"`, `Field(default=...)`, `os.getenv("PREFIX", "/api")`), nested settings, properties |
| Ways to write it | loops over routers, a function that makes a router or is handed the application, `self.router` of a class, `add_api_route`, a path in a constant |

- A router that is included twice serves its routes at both places: two endpoints. One that is included nowhere, or under a prefix that cannot be read, has `prefix_complete` false and the
  part of the path that is known.
- What a test puts together counts for the routes of the test only.
- **Not followed:** a setting without a default, a value that depends on a condition, routers found with `importlib`. `root_path` and what a server in front of the application changes are no part of
  the path.

## SQL as text

`src/coderag/adapters/sql.py` (S30) says which tables a text of SQL uses. It knows neither the language of the code nor a database driver: SQL is recognised by its shape, so it does not matter
which function gets the text. An extractor of a language cuts its texts into pieces and gaps (what the code fills in) and gets the tables with their lines; it makes a DataAccess of each, with the
framework and `via` `sql`, the `collection` without schema and quotes, no entity, and the function around the text as owner.

| Operation | Tables |
|---|---|
| `read` | after `FROM` and `JOIN`, also in subqueries, WITH parts, the `SELECT` of an `INSERT`, the `FROM` of an `UPDATE` and the `USING` of a `DELETE` |
| `write` | `INSERT INTO`, `UPDATE`, `MERGE INTO`, `REPLACE INTO`; an `INSERT` with `ON CONFLICT DO UPDATE` is one write |
| `delete` | `DELETE FROM`, `TRUNCATE` |

- **One record for each table and operation of a statement**, on the line of the name.
- **Parts of a statement count too:** `query += " JOIN orders o ON o.id = i.order_id"`. The names of WITH parts are no tables, also when they are defined in another text of the same function.
- **A name in a variable is looked up:** a constant of any file, an attribute, each item of a loop, what callers in the same file hand to a function. A name that only the running program knows
  leaves the record open: `open` is `computed`.
- **Python** (`sql`): strings beside each other, f-strings, `+`, `%`, `.format()`, `" ".join([...])`, `sql.SQL(...)` with `sql.Identifier(...)`. Docstrings are not read.
- **TypeScript** (`sql`): strings, templates, tagged templates (``sql`...` ``), `+`, `[...].join(" ")`; loops are `for (const table of tables)` and `tables.map((table) => ...)`.
- **Left out:** statements that make or change tables (`CREATE TABLE ... AS SELECT` too), functions that give rows (`unnest(...)`), the body of a function
  (that of a `DO $$` is read: it runs at once), and queries that an ORM or a query builder makes. A record has no entity: which model stands for a table is not looked up.

## The TypeScript adapter

`typescript` (S28), in `src/coderag/adapters/typescript/`, reads TypeScript, JavaScript, TSX and JSX with eight extractors. How well it finds things is in
[eval/README.md](../eval/README.md#the-universal-linker-calls-whole-paths-sql-and-links-sprint-30).

| Extractor | Concept | What it reads |
|---|---|---|
| `react` | UiUnit | components and hooks |
| `react-router`, `next` | UiRoute | routes written as elements, objects or files; `next` also gives the `rewrites` of `next.config` as Proxy |
| `vite` | Proxy | `server.proxy` of `vite.config` |
| `fetch`, `axios`, `http-client` | ApiCall | requests, also through functions, hooks and classes of the project; `http-client` is every other client |
| `sql` | DataAccess | [SQL as text](#sql-as-text) |

**How a call gets its address.** Reading a file turns its expressions into small records: what a name holds, what a function returns, what is called with what. Linking follows them
through the project. Nothing is run.

| Followed | |
|---|---|
| Functions | wrappers on up to 8 levels, hooks, factories, objects of functions, classes with what their constructor gets, a component that is told a path by a property |
| Values | constants of any file, templates, `+=`, what a variable held before it is given a value again, `env.API \|\| "/api"` |
| Conditions | each way they can turn out, at most 12; in a browser `typeof window` and the like are known |
| Clients | `fetch`, also one that is handed in as `fetcher: typeof fetch`; axios with its instances and `defaults`, `openapi-fetch`, `XMLHttpRequest`, ky, jQuery; `api.get("/users")` also where the code does not show what `api` is |
| Placeholders | `build("/users/:id", { id })` and `api.GET("/users/{id}")` ask for `/users/{id}` |
| Packages | those of a workspace, and those of the repository that a `package.json` names as a dependency |
| Fields with a written type | `this.repo.save()` leads to the class, through an interface or an abstract class to all classes that implement it. Those of tests count for tests only |

- **What is not known stays open.** The first value of a state (`const [id, setId] = useState("")`) says nothing of the later ones, and `id ?? ""` is the id. Only an address or the default of a
  setting stands in for something unknown.
- **A wrapper has no path:** the call in it is `open` with the reason `parameter`, and each call of the wrapper is a record of its own.
- **A function out of a React context** leads to what the Provider gives: `createContext`, `<X.Provider value={...}>` (or `<X value={...}>`), `useContext(X)` or `use(X)`, in any file and through hooks around them, of React or Preact.
  A function that is written inside the component of the Provider has no symbol of its own, so the call leads to that component. With several Providers all are `candidates` (`through` is `provider`), also when what one of them gives is not
  known. Providers of tests and mocks are none for other code; without a Provider the value of `createContext(...)` counts. Only names are tied this way: the calls to an API are read as if the rule did not exist, so the base address of a client that comes out of a context stays unknown.
  Not followed: a context that a function makes, `Consumer`, `contextType`, and contexts of other libraries.
- **Not followed:** functions that ask and are handed in as a property or a parameter (`onSave`; ``(ask, id) => ask(`/users/${id}`)``), RTK Query,
  `EventSource` and `WebSocket`, addresses that a library puts together. A variable has the value it is given last, wherever it is used.
- **Not read:** files the scan leaves out, so the calls of a generated client (`sdk.gen.ts`) are missing.

## The C# adapter

`csharp` (S29), in `src/coderag/adapters/csharp/`, with three extractors. How well it finds things is in
[eval/README.md](../eval/README.md#the-c-adapter-labelled-endpoints-registrations-and-data-access-sprint-29).

| Extractor | Concept | What it reads |
|---|---|---|
| `aspnet-services` | Binding, `provide` | `AddScoped<I, C>()` and its relatives, factories, open generics (`typeof(IRepository<>)`), keyed services, descriptors, `AddDbContext`, hosted services; also in extension methods |
| `aspnet` | Endpoint | actions of controllers (inherited routes, `[controller]`, `[action]`) and `MapGet` and its relatives, with the prefixes of `MapGroup` followed through variables, parameters and extension methods |
| `efcore` | DataAccess | uses of sets (`db.Users`, `Set<T>()`, fields), entities handed to a context, `SaveChanges`, SQL as text, `DbSet` declarations |

- **All facts are made when linking.** Whether `db.Users` is a set, or where a group is mounted, is mostly said in another file. So the facts are
  in the graph and not on the chunks.
- **A unit is a `.csproj` with the projects it refers to**, `Directory.Build.props` and implicit `using`s included. The parts of a `partial` class are one type.
- **Types are looked up the way C# does it**, by namespace, `using` and nesting. A name that cannot be seen from its file is not guessed from
  being the only one of its kind: it stays open.
- **A call through an interface** has the method of the interface as `target`. What can run is in `candidates`: the registered class (`through` is `di`) or,
  without a registration, all classes that implement it (`implementation`). Registrations of test projects do not count for the program.
- **Generics carry their arguments.** A call of `IRepository<User>` whose set is `Set<T>()` in `Repository<T>` gives a DataAccess with the entity `User`,
  `via` `call` and the use inside the class in `derived_from`. That use itself has no entity: `open` is `type_parameter`, the entities seen are its candidates.
- **Mediators:** `Send` and `Publish` of `IMediator`, `ISender` and `IPublisher` lead to the handler of the message when there is exactly one; otherwise the call
  stays open with the reason `mediator`, and several handlers are its candidates.

| `open` | |
|---|---|
| Endpoint | `conventional`: only a route pattern reaches it; `computed`: a part of the address is not written; `uncalled`: nothing calls the method that maps it; `prefix`: what it is mapped on is not known |
| Binding | `scan`: the types are found by looking through an assembly; `factory`: a function builds it; `none`: the call names nothing |
| DataAccess | `type_parameter`; `untyped`: the type of what is handed over is not known |

**What it does not do:** it runs no compiler, so an overload is chosen by number and evident types of the arguments. A method that only a framework calls
(middleware, filters, `OnModelCreating`) has no caller. A change of a loaded entity (`user.Name = name`) is found as the read and the `SaveChanges` around it, not as
a write. SQL in text names no table. A generic method of a class that is not generic itself gives no record for each entity it is called with.

## Three adapters on paper

They were used to try the contract on languages it was not made from. Those for ASP.NET and React are written since; Spring is not.

### ASP.NET with Entity Framework

```csharp
[Route("api/[controller]")]
public class AuthController(IUserService users) : ControllerBase {
    [HttpPost("register")]
    public Task<ActionResult<UserDto>> Register(RegisterDto dto) => ...
}
builder.Services.AddScoped<IUserService, UserService>();      // Program.cs
db.Users.Add(user); await db.SaveChangesAsync();              // UserService.cs
public DbSet<User> Users { get; set; }                        // AppDbContext.cs
```

| Record | |
|---|---|
| Endpoint | `POST /api/auth/register`, handler `AuthController.Register`, request `RegisterDto`, response `UserDto`, high |
| Binding | require, key `IUserService`, owner `AuthController`, mechanism `constructor` |
| Binding | provide, key `IUserService`, provider `UserService`, lifetime `scoped`, mechanism `aspnet.services` |
| DataAccess | write, collection `Users`, store `AppDbContext`, owner `UserService.Create` |
| DataAccess | declare, entity `User`, collection `Users`, store `AppDbContext` |

Written since as [the C# adapter](#the-c-adapter), which gives no `require` for constructors: the calls through the field lead to the class directly.
Where it strained on paper:

- `user.Name = name; await db.SaveChangesAsync();` writes something the line does not name.
- Services registered by scanning an assembly are not visible.
- One interface can have several registrations; all of them are kept and the choice is left open.

### React with fetch and axios

```ts
export const api = axios.create({ baseURL: env.API + "/api" });   // api.ts
await api.post<UserDto>("/auth/register", form);                  // RegisterForm.tsx
await fetch(`/api/users/${id}`, { method: "DELETE" });
```

| Record | |
|---|---|
| Mount | prefix `/api`, target `api` |
| ApiCall | `POST /auth/register`, base `api`, client `axios`, medium |
| ApiCall | `DELETE /api/users/{}`, client `fetch`, medium |

Where it strains:

- The prefix is in another file. That is why `base` is a `Ref`: it is followed through the import.
- The value of `env.API` is not known: `host` stays empty.
- A URL in a variable gives a call without a `path`, `low`.
- A wrapper of the project's own, `request("/users")`, is not recognised by an extractor for axios. (Since
  sprint 28 the extractor `http-client` reads such calls: linking follows the wrapper to the request it sends.)

### Spring

```java
@RestController @RequestMapping("/api/auth")
class AuthController {
    AuthController(UserService users) { ... }
    @PostMapping("/register") UserDto register(@RequestBody RegisterDto dto) { ... }
}
@Service class UserServiceImpl implements UserService { ... repo.save(user); }
interface UserRepository extends JpaRepository<User, Long> {}
```

| Record | |
|---|---|
| Endpoint | `POST /api/auth/register`, handler `AuthController.register`, request `RegisterDto`, response `UserDto`, high |
| Binding | require, key `UserService`, owner `AuthController`, mechanism `constructor` |
| Binding | provide, key `UserService`, provider `UserServiceImpl`, mechanism `spring.component` |
| DataAccess | write, store `UserRepository`, owner `UserServiceImpl.create` |
| DataAccess | declare, entity `User`, store `UserRepository` |

Where it strains:

- `server.servlet.context-path` in `application.yml` adds a prefix to every path: `prefix_complete` is
  false, and the adapter must be able to claim configuration files.
- `repo.save(user)` does not say what is stored; that is in the type parameter of another file.
- `findByEmail` is a query only by its name: `medium` at best.

## What is defined and not used yet

| | Used from |
|---|---|
| Endpoint and Binding, by `fastapi` | S25 |
| Readers for languages without an adapter; file names of tests per language; the kinds `interface`, `struct` and `enum` | S26 |
| Several project units in a repository | S28 |
| ApiCall, Mount, UiUnit and UiRoute; tables for them in the graph; `held_in` | S28 |
| DataAccess; Binding with `provide`, `key` and `lifetime` | S29 |
| Proxy; `candidates` of an ApiCall; endpoints derived from a route and its prefixes | S30 |
| `request_type` and `response_type` | not yet |

The graph has schema version 5. Version 2 added the table of readers: endpoints fill `routes` and FastAPI's
bindings fill `depends`. Version 3 added:

| Table | |
|---|---|
| `config_files` | the configuration files an adapter reads; a change in one rebuilds the graph |
| `held_in` | functions without a chunk of their own (those of an object), with the chunk they stand in |
| `named_files`, `name_calls` | the files an adapter reads that have, beside the resolved calls, calls tied by name alone, and those calls: what `CONTEXT_LINKS=names` follows |
| `api_calls`, `mounts`, `ui_units`, `ui_routes` | the facts of a front end; a call that is not resolved is kept with the reason in `open`, and `final` marks the calls that count |

Version 4 added what a back end says:

| Table | |
|---|---|
| `call_candidates` | what can run behind a call, in order, with `through` |
| `endpoints` | endpoints with candidates, prefix, handler and `open`; those of ASP.NET are in `routes` too, and since S30 the whole paths of FastAPI are here, its routes as they are written in `routes` |
| `bindings`, `data_access` | the registrations of a container and the uses of a store |
| `fact_candidates` | the symbols a fact can mean when there are several |

Version 5 added what answers the calls to an API ([the linker](#from-a-call-to-its-endpoint)):

| Table | |
|---|---|
| `proxies`, `api_call_candidates` | the proxies of a front end; the other addresses a call can ask for |
| `api_links` | one row for every final call: `matched`, `ambiguous` or `unmatched`, with the reason, and what brought the two paths together |
| `api_link_endpoints` | the endpoints of a call, in order |

Python alone fills only `mounts`, `endpoints` and, where it holds SQL, `data_access` of the tables since version 3; the dependencies of FastAPI stay in `depends`. A graph
of an older version can still be read, with less in it. The next index run builds it again, because the version of the linker is not in it.
