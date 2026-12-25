# Evaluation data

`golden.jsonl` is the **golden set**: 30 questions about the pinned FastAPI source
(`data/repos/fastapi`, tag `0.143.0`), each with the places in the code that answer it. `g01`-`g15`
(set v0) were written in sprint 05, `g16`-`g30` in sprint 11. The questions are never edited: a
change of the set is a new batch. `rag eval` uses it to measure retrieval (does the right file,
symbol or line range come back?); later sprints use it to measure answers (is the citation right?).

| | `g01`-`g15` | `g16`-`g30` | Together |
|---|---:|---:|---:|
| `definition` | 3 | 3 | 6 |
| `how_it_works` | 3 | 3 | 6 |
| `flow` | 3 | 3 | 6 |
| `dependencies` | 3 | 3 | 6 |
| `multi_file` | 3 | 3 | 6 |
| Answer only in `fastapi/` | 10 | 9 | 19 |
| Answer only in `tests/` | 4 | 4 | 8 |
| Answer in both | 1 | 2 | 3 |

## Schema

One JSON object per line. Unknown fields are rejected.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `id` | string | yes | Unique, `g01` … `g30` |
| `question` | string | yes | One line, English, how a FastAPI user would ask it. Must not name a file (no `.py`) |
| `type` | string | yes | `definition`, `how_it_works`, `flow`, `dependencies` or `multi_file` (below) |
| `expected_files` | list of strings | yes | Repository-relative `.py` paths with `/`, of files that are **indexed**: under `fastapi/` or `tests/`, never `docs_src/` or `scripts/`. A `multi_file` question lists at least two |
| `expected_symbols` | list of strings | yes | `path::Qualified.name`: a function, class or method (at module level or inside a class), or a module-level variable. The path must be one of `expected_files` |
| `expected_lines` | list of `{file, start, end}` | no | 1-based, inclusive line ranges of the core of the answer. `file` must be one of `expected_files`; the range must touch one of that file's expected symbols |
| `note` | string | no | One sentence on why these places answer the question |

Question types:

- `definition`: where is a class, function or constant defined.
- `how_it_works`: how one feature, class or function works.
- `flow`: follow something through the code, in order, from A to B.
- `dependencies`: which dependencies (`Depends`, `Security`) an endpoint, router or app declares,
  or how declared dependencies are collected and combined.
- `multi_file`: the complete answer needs at least two files.

Example (not part of the set):

```json
{"id": "g00", "question": "Where is the exception class that FastAPI applications raise to return an HTTP error defined?", "type": "definition", "expected_files": ["fastapi/exceptions.py"], "expected_symbols": ["fastapi/exceptions.py::HTTPException"], "note": "The class subclasses Starlette's HTTPException."}
```

## Checking

`tests/test_golden.py` loads the set and checks every expected file, symbol and line range against
the clone with Python's own parser (`coderag.eval.golden`). Without the clone those checks are
skipped; the schema checks always run.

## How the questions were written

### `g01`-`g15` (sprint 05)

The questions were written by a subagent that was given the FastAPI clone and the schema, and
nothing else. The aim is that they are the questions someone using FastAPI would ask, not
questions chosen to suit this project's chunker or retrieval. The agent was told not to read
`src/`, `notes/`, `reports/`, `eval/` or any other file of this repository. That is an instruction,
not something the tools enforce, so the agent was also asked to list the files it opened. The
agent did not write any file; its answer was saved as `golden.jsonl` and then checked by the test
above. Where the check found a wrong symbol name or line range, only that field was corrected,
against the clone; no question was changed or replaced. The corrections are in `notes/sprint-05.md`.

The instruction given to the agent, word for word:

````text
You are writing evaluation questions for a retrieval system that answers questions about the FastAPI source code. Write them the way a person who USES FastAPI (or reads its code) would ask them.

WHERE YOU MAY LOOK
- Only the directory data/repos/fastapi (a pinned clone of FastAPI 0.143.0). Read it with the file and search tools.
- Do not open anything else in this repository: not src/, notes/, reports/, eval/, README.md, CLAUDE.md, pyproject.toml, nor any file outside data/repos/fastapi. Do not run any tool or script of this repository.
- Do not create, edit or delete any file anywhere. Your whole result is your final message.
- You may read the clone's docs/ (markdown) to see what users ask about, but every answer you point to must be in a .py file under fastapi/ or tests/ of the clone. Do not use docs_src/ or scripts/: those files are not part of the data the system will search.

WHAT TO WRITE
Exactly 15 questions, 3 of each type:
- definition: where is a class, function or constant defined (and what is it).
- how_it_works: how one feature, class or function works.
- flow: follow something through the code in order, from A to B (for example from X happening to Y being returned or produced).
- dependencies: which dependencies (Depends, Security) an endpoint, router or app declares, or how declared dependencies are collected and combined.
- multi_file: the complete answer needs at least two files (for example a definition in one file and where it is used or configured in another).

Spread them: at least 8 questions whose expected files are all under fastapi/, and at least 4 whose expected files are all under tests/. The rest may mix. Mix easy questions (a distinctive name) and harder ones (the answer needs understanding, not a keyword). Each question must have an answer that someone could verify by reading the expected places.

THE QUESTIONS
- English, one line, natural phrasing. Public API names are fine (Depends, APIRouter, OAuth2PasswordBearer, ...). Do not mention file names or paths and do not write ".py" in a question.
- Do not copy wording from comments or docstrings just to make the question easy to match.

THE FORMAT
One JSON object per line (JSON Lines), these fields only:
- id: "g01" ... "g15", unique.
- question: string.
- type: one of "definition", "how_it_works", "flow", "dependencies", "multi_file".
- expected_files: list of paths relative to the clone root, with "/", for example "fastapi/routing.py" or "tests/test_something.py". Every file must exist, be a .py file under fastapi/ or tests/, and really contain the answer. A multi_file question lists at least two.
- expected_symbols: list of "path::Qualified.name" strings, 1 to 4 per question: a function, class or method defined at module level or directly in a class body (for example "fastapi/routing.py::APIRouter.add_api_route"), or a variable assigned at module level. The path must be one of expected_files and the name must exist there exactly as written. Open the file and check.
- expected_lines: optional list of {"file": ..., "start": N, "end": M}: 1-based, inclusive lines of the core of the answer, only if you have read those exact lines. The file must be one of expected_files and the range must lie inside a listed symbol of that file or overlap it.
- note: optional, one sentence on why these places answer the question.

YOUR FINAL MESSAGE
1. A single code block with the 15 JSON lines and nothing else.
2. After it, a short plain paragraph: the files you opened (by path), and a sentence saying whether you looked at anything outside data/repos/fastapi.
````

### `g16`-`g30` (sprint 11)

The second batch was written the same way, by a fresh subagent with the instruction below (the
same text, with the ids `g16` ... `g30`). It was not shown the first batch, `src/`, `reports/`
or any result. It listed the files it opened (all inside the clone) and said it looked at nothing
else; as before that is its word, not something the tools enforce. It wrote no file; its answer
was saved as it came, and the same check as before (every file, symbol and line range against the
clone, with Python's own parser) found no problem in any of the 15 lines.

Not being shown the first batch has a price: some questions came out about the same places as a
question of the first batch. Where a question of the new batch had at least 75 % of its
`expected_symbols` in common with one question of the first batch (`g16`, `g21`, `g22` and `g27`
did), the same subagent was asked to write a replacement of the same id and type with the same
answer location (`fastapi/` or `tests/`), and told which symbols to stay away from (the symbols
of the questions it replaced, which are the ones the first batch also uses; that tells it which
topics the first batch covers, but not what is in them). `g22` needed a second
round. Nothing was edited by hand; the questions of the first batch were not touched. No pair of
questions of the set now shares more than 67 % of its symbols
(`test_no_question_asks_about_the_places_another_one_already_covers`).

The instruction given to the agent, word for word:

````text
You are writing evaluation questions for a retrieval system that answers questions about the FastAPI source code. Write them the way a person who USES FastAPI (or reads its code) would ask them.

WHERE YOU MAY LOOK
- Only the directory data/repos/fastapi (a pinned clone of FastAPI 0.143.0). Read it with the file and search tools.
- Do not open anything else in this repository: not src/, notes/, reports/, eval/, README.md, CLAUDE.md, pyproject.toml, nor any file outside data/repos/fastapi. Do not run any tool or script of this repository.
- Do not create, edit or delete any file anywhere. Your whole result is your final message.
- You may read the clone's docs/ (markdown) to see what users ask about, but every answer you point to must be in a .py file under fastapi/ or tests/ of the clone. Do not use docs_src/ or scripts/: those files are not part of the data the system will search.

WHAT TO WRITE
Exactly 15 questions, 3 of each type:
- definition: where is a class, function or constant defined (and what is it).
- how_it_works: how one feature, class or function works.
- flow: follow something through the code in order, from A to B (for example from X happening to Y being returned or produced).
- dependencies: which dependencies (Depends, Security) an endpoint, router or app declares, or how declared dependencies are collected and combined.
- multi_file: the complete answer needs at least two files (for example a definition in one file and where it is used or configured in another).

Spread them: at least 8 questions whose expected files are all under fastapi/, and at least 4 whose expected files are all under tests/. The rest may mix. Mix easy questions (a distinctive name) and harder ones (the answer needs understanding, not a keyword). Each question must have an answer that someone could verify by reading the expected places.

THE QUESTIONS
- English, one line, natural phrasing. Public API names are fine (Depends, APIRouter, OAuth2PasswordBearer, ...). Do not mention file names or paths and do not write ".py" in a question.
- Do not copy wording from comments or docstrings just to make the question easy to match.

THE FORMAT
One JSON object per line (JSON Lines), these fields only:
- id: "g16" ... "g30", unique.
- question: string.
- type: one of "definition", "how_it_works", "flow", "dependencies", "multi_file".
- expected_files: list of paths relative to the clone root, with "/", for example "fastapi/routing.py" or "tests/test_something.py". Every file must exist, be a .py file under fastapi/ or tests/, and really contain the answer. A multi_file question lists at least two.
- expected_symbols: list of "path::Qualified.name" strings, 1 to 4 per question: a function, class or method defined at module level or directly in a class body (for example "fastapi/routing.py::APIRouter.add_api_route"), or a variable assigned at module level. The path must be one of expected_files and the name must exist there exactly as written. Open the file and check.
- expected_lines: optional list of {"file": ..., "start": N, "end": M}: 1-based, inclusive lines of the core of the answer, only if you have read those exact lines. The file must be one of expected_files and the range must lie inside a listed symbol of that file or overlap it.
- note: optional, one sentence on why these places answer the question.

YOUR FINAL MESSAGE
1. A single code block with the 15 JSON lines and nothing else.
2. After it, a short plain paragraph: the files you opened (by path), and a sentence saying whether you looked at anything outside data/repos/fastapi.
````

The follow-up message for the replacements, in short: "Replace g16, g21, g22 and g27: each asks about code that another question of the set already covers. Same ids, same types, same answer location (g21 under `tests/`, the others under `fastapi/`); do not use these symbols, and do not take the same topic" followed by a list of the symbols. For `g22`, a second message of the same kind.
