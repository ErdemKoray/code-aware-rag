# A second repository: click

Does the pipeline work on a repository it was not built around? Everything so far was measured on
FastAPI. Here the same code, with the same settings, indexes [click](https://github.com/pallets/click)
and answers 10 questions about it. This is a generalization check: **no setting was chosen on it.**

## Setup

- Repository: `pallets/click`, tag `8.5.1` (commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`), in
  `data/repos/click`. A command line library in a `src` layout, with no routes and no `Depends`.
- Its own index folder (`INDEX_DIR=data/index/click`); the FastAPI index is untouched.
- Questions: [eval/click.jsonl](../eval/click.jsonl), two of each type, with 47 key points
  ([eval/click_notes.jsonl](../eval/click_notes.jsonl)), written by a subagent that read only the
  click clone ([eval/README.md](../eval/README.md)).
- Index: 1,513 chunks from 91 files, 290,876 embedding tokens ($0.0175 at list price), 30 s.
- Answers and judge: `claude-haiku-5-5`, each answer scored twice.

## Retrieval

| Search | Hit@5 | Hit@10 | Recall@10 | MRR | Place hit@10 |
|---|---:|---:|---:|---:|---:|
| dense | 10/10 | 10/10 | 0.867 | 0.825 | 10/10 |
| sparse | 7/10 | 8/10 | 0.800 | 0.581 | 5/10 |
| hybrid (default) | 9/10 | 10/10 | 0.967 | 0.794 | 10/10 |

Hybrid search finds an expected file in the top 10 for every question and almost every expected file.
As on FastAPI, the word search alone is clearly weaker than the vector search, and fusing the two
brings in files that either one misses (Recall@10 0.967 against 0.867 and 0.800). The fused order is
a little worse than the dense one (MRR 0.794 against 0.825). With 10 questions, one place more or
less moves these numbers by 0.1.

## Answers

Two measurements. The first found a bug (below); the second is with the bug fixed.

| | Graph as it was (`28a868a`) | `src` layout fixed (`35b7ff2`) |
|---|---:|---:|
| Correctness (1-5) | 4.00 | 3.80 |
| Groundedness | 4.70 | 4.80 |
| Citation score | 4.30 | 4.60 |
| Citations the checker refused | 0 of 136 | 1 of 112 |
| Key points whose code was in the context | 40 of 47 | 38 of 47 |

The scores are the run reports' (the judge's first scoring); with the mean of both scorings the
correctness is 4.05 and 3.85. Runs: [eval/click/](eval/click/).

**The level cannot be compared with the FastAPI numbers**: other questions, another writer, a
repository a quarter of the size in chunks. What can be said is that nothing broke: every question
was answered with citations, and the types that are hard on FastAPI (flow, several files) are the
hard ones here too.

Where the answers lost points:

- **c05** (in what order does an option get its value): the base `Parameter.consume_value` and
  `handle_parse_result` never reached the context. `core.py` is 150 KB and several classes define
  methods of the same name; the search returned other ones. A search failure, as in the flow
  questions on FastAPI.
- **c10** (from a bad command line to the exit status): the lines of `Command.main` that catch the
  exception were not in the context. The same kind.
- **c01** (which marker tells "no value" from `None`): the answer is right about the marker and was
  scored down for details of it that the question did not ask about; one of them (copying a
  sentinel) was not in the context.

## Where the FastAPI assumptions did not carry over

### 1. Module names assumed a flat layout (a bug, fixed)

A module was named after its folders, so `src/click/core.py` was `src.click.core`. The tests and the
examples say `import click`, which counted as **another library**: the two most used base classes of
the repository showed as `click.ParamType` and `click.Group`, external. FastAPI has no `src` folder,
so this never showed.

| Click's graph | Before | After |
|---|---:|---:|
| Calls tied to a definition of the repository | 12.8% | 32.3% |
| Calls counted as another library's | 22.0% | 2.3% |
| Inheritance links that reach a class of the repository | 44 of 90 | 59 of 90 |

Now a `src` folder that is not a package is left out of the names too. The fix was decided from
these counts, before the second measurement, and FastAPI's graph does not change.

### 2. A better graph did not give better answers

With more calls resolved, the graph adds more callees, and some are hubs: `echo` (95 lines) is
called from everywhere. Graph additions have priority over the further search results that fill the
budget, so a hub pushes out results that hold the answer: that is what cost c01 and c05 a point each
(the other eight scored the same). Two points on 10 questions is within the noise, and nothing was
changed for it: skipping or ranking down hub callees would be a setting, to be tried on the golden
set first. It is an open item.

### 3. Route and `Depends` enrichment: inert

Click declares no routes and no dependencies, and the parser found none (no false positives). The
`routes:` and `deps:` fields, the endpoint rows of the graph and the `dependencies` relation of the
context expansion add nothing here. Nothing replaces them: what ties a click program together
(`@click.command`, `@click.option`, a group's subcommands) is not read as a relation. A question
about which options a command has rests on search and on the decorators being part of the function's
chunk.

### 4. Test share and test weighting

| | FastAPI | click |
|---|---:|---:|
| Chunks that are tests | 87.9% | 49.4% |
| Chunks of the library itself | 12.1% | 43.9% |
| Test chunks among the top 10 of a hybrid search, on each repository's questions | 45% | 34% |

`RRF_TEST_WEIGHT=0.8` (ranking test chunks down) was chosen for a repository that is mostly tests.
On click it did no visible harm: both questions whose answer is a test found it (ranks 3 and 1) and
were scored 5. Whether 1.0 would be better here was not tried: that would be choosing a setting on
these questions.

### 5. Smaller things

- **Pruned folders.** The scanner skips `docs_src` and `scripts` because FastAPI's hold examples and
  tools. Click has neither; a repository with a real package called `scripts` would lose it without a
  word beyond the scan report.
- **Examples.** Click's `examples/` (101 chunks, 6.7%) is indexed as source code and competes with
  the library in search. FastAPI's examples were in the pruned `docs_src`.
- **The evaluation itself** had the name FastAPI in the judge's rubric and allowed key points only
  under `fastapi/` and `tests/`. Both now follow the repository.

## Limits

10 questions on one more repository, both of them Python libraries with tests. The writer of the
questions, the answering model and the judge are Claude models, and no human scored anything. The
tool the writer ran in put this project's instructions into its context (not the code, not any
result).

## Spending

Claude API $0.085 (the two answer runs); Voyage 291,101 tokens (the index and 10 queries), inside
the free quota.

## Reproducing

```powershell
git clone --depth 1 --branch 8.5.1 https://github.com/pallets/click data/repos/click
$env:REPO_PATH = "data/repos/click"; $env:INDEX_DIR = "data/index/click"
uv run python -m coderag index
uv run python -m coderag eval --mode hybrid --answers --judge-repeats 2 `
  --golden eval/click.jsonl --notes eval/click_notes.jsonl --runs reports/eval/click
Remove-Item Env:REPO_PATH, Env:INDEX_DIR
```
