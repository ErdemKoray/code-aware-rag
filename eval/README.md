# Evaluation data

`golden.jsonl` is the **golden set**: 50 questions about the pinned FastAPI source
(`data/repos/fastapi`, tag `0.143.0`), each with the places in the code that answer it. `g01`-`g15`
(set v0) were written in sprint 05, `g16`-`g30` in sprint 11, `g31`-`g50` in sprint 17. The
questions are never edited: a change of the set is a new batch. `rag eval` uses it to measure
retrieval (does the right file, symbol or line range come back?) and, with `--answers`, the answers
(is it correct, grounded in the context, is the citation right?).

| | `g01`-`g15` | `g16`-`g30` | `g31`-`g50` | Together |
|---|---:|---:|---:|---:|
| `definition` | 3 | 3 | 4 | 10 |
| `how_it_works` | 3 | 3 | 4 | 10 |
| `flow` | 3 | 3 | 4 | 10 |
| `dependencies` | 3 | 3 | 4 | 10 |
| `multi_file` | 3 | 3 | 4 | 10 |
| Answer only in `fastapi/` | 10 | 9 | 13 | 32 |
| Answer only in `tests/` | 4 | 4 | 5 | 13 |
| Answer in both | 1 | 2 | 2 | 5 |

`answer_notes.jsonl` holds, for every one of the 50 questions, the **key points** a correct answer
must state (below).

## The held-out set (`heldout.jsonl`, `heldout_notes.jsonl`)

25 more questions, `h01`-`h25`, five of each type, with their key points (`heldout_notes.jsonl`, same
format as `answer_notes.jsonl`). The pipeline's settings were chosen on the golden set, so what the
golden set says about them flatters them; these questions were chosen on nothing.

**The rule.** The held-out set is never used to choose anything: no sweep, grid, prompt change or
debugging on it. It is used only for decisions fixed beforehand: what is compared and which result
leads to which decision is written and committed first, then it is measured and the rule followed.
A number seen once is no longer unseen, so every use is listed here:

| Sprint | Decision | Result |
|---|---|---|
| 19 | the defaults: fill the budget, rerank, both, or neither | [reports/heldout.md](../reports/heldout.md) |
| 22 | is the Qdrant server with the copied index the same as the local index? (rule below) | yes: the held-out results are the same; one golden sparse score differs by one float32 step (1.09e-5) |
| 23 | documentation in the context: the winner of the rule, `extra`, on the held-out contexts (step 4 of the rule below) | no expected file or symbol is lost (0 of 25) |
| 23 | is `extra` the default? Answers with and without documentation (rule of the answers, below) | yes: held-out correctness 4.30 → 4.28, no drop of 2 points or more; the other conditions hold too ([reports/docs_answers.md](../reports/docs_answers.md)) |
| 24 | did the job queue and the kept question vectors change any result? (parity, rule below) | no: 0 differences in 126,531 values, nothing sent or paid |
| 25 | did the adapter contract change any result? (parity at the start and at the end, rule below) | no: 0 differences in 126,531 values at the start and at the end; what the index and the graph are made of is the same too |
| 26 | did the universal core change any result of FastAPI or click? (parity at the start and at the end, rule below) | no: 0 differences in 126,531 values at the start and at the end; what the index and the graph are made of is the same too |
| 27 | did the new repositories, the question set and its measurement change any result of FastAPI or click? (parity at the end, rule below) | no: 0 differences in 126,531 values |
| 28 | did the front-end adapter change any result of FastAPI or click? (parity at the end, rule below) | no: 0 differences in 126,531 values; what the index and the graph are made of is the same too |
| 29 | did the C# adapter change any result of FastAPI or click? (parity at the end, [rule](#what-must-not-change)) | no: 0 differences in 126,531 values; what the index and the graph are made of is the same too |
| 30 | did the linker change any result of FastAPI or click? (parity at the end of stage 1, [rule](#what-must-not-change-1)) | no: 0 differences in 126,531 values; in the graph only the tables named beforehand differ |

**Rule of sprint 27, committed before measuring.** The sprint adds three repositories, a question set and
its measurement; it changes nothing that search, context or answers give. Once, at its end,
`python -m coderag.eval.parity run` measures from the caches (local index) and is compared with the last
snapshot of sprint 26 (`data/out/s26/parity-after`), with the meaning of *same* of the rule of sprint 22. *All the
same:* the sprint changed no result. *Any difference:* its cause is looked for on the golden sets only and
the code is corrected; no setting is chosen or changed from these numbers. The new held-out set
(`cross_stack_heldout.jsonl`) is no part of it and is not measured.

**Result of sprint 27.** 0 differences in 126,531 values, on the third run. The first two were cut short: a
process ended with a Windows access violation (`0xC0000005`), each time in another command and each time after
its result was written. What they had written, 6,873 and 10,318 values, had no difference either. The runs were
repeated because they were incomplete, not because of a number; see [notes/sprint-27.md](../notes/sprint-27.md).

**Rule of sprint 26, committed before measuring.** The sprint adds readers for other languages and for
configuration files, and keeps the versions of the readers. FastAPI and click stay in the scope they
have (`adapters`: Python and Markdown only), so nothing search, context or answers give may change.
`python -m coderag.eval.parity run` measures from the caches (local index) twice: at the start, with
the code as sprint 25 left it, compared with the last snapshot of sprint 25 (`data/out/s25/after`);
and at the end, compared with the start. *Same* means what it means in the rule of sprint 22. The
makers are compared too (`python -m coderag.eval.makers`), at the start and at the end: chunks,
embedding texts, payloads, documentation sections, file records and graph rows. Two tables of the
graph are left out of that comparison, and only these: `meta` (its schema version goes from 1 to 2)
and `readers` (new: which reader, in which version, read each file). They say which version of the
program made the graph file, not what the repository holds, and this sprint changes them on purpose.
`rag index --dry-run` must have nothing to embed, move or remove. *All the same:* the sprint changed
no result. *Any difference:* its cause is looked for in the makers and on the golden sets only and the
code is corrected; the index is not made again to make a difference go away, no other table or field
is taken out of the comparison, and no setting is chosen or changed from these numbers.

**Result of sprint 26.** At the start, against the last snapshot of sprint 25, and at the end, against
the start: 22 files, 126,531 values, no difference (largest score difference 0). The makers, without
the two tables named in the rule: 31,814 lines of FastAPI and 8,301 of click, no difference.
`rag index --dry-run` had nothing to embed, move or remove in either repository. The graphs were made
again for their new schema with a limit of 0 tokens. No request was sent and nothing was paid.

**Rule of sprint 25, committed before measuring.** The sprint moves the Python and Markdown code
behind an adapter contract; it is not meant to change what search, context or answers give.
`python -m coderag.eval.parity run` measures from the caches (local index) twice: at the start, with
the code as sprint 24 left it, compared with the snapshot of sprint 24 (`data/out/s24/parity`); and
at the end, with the sprint's code, compared with the start. *Same* means what it means in the rule
of sprint 22. The parity run reads the stored index and graph and would not notice a change in how
they are made, so the makers are compared as well, without any question: every chunk with all its
fields, every embedding text, every row of the graph and the record of every file, of FastAPI and
click, before and after, must be equal, and `rag index --dry-run` must have nothing to embed, move
or remove. *All the same:* the sprint changed no result. *Any difference:* its cause is looked for in
the makers and on the golden sets only and the code is corrected; the index is not made again to
make a difference go away, and no setting is chosen or changed from these numbers.

**Result of sprint 25.** At the start, against the snapshot of sprint 24, and at the end, against the
start: 22 files, 126,531 values, no difference (largest score difference 0). The makers: 31,816 lines
of FastAPI and 8,303 of click (chunks, embedding texts, payloads, documentation sections, file
records, graph rows), no difference. `rag index --dry-run` had nothing to embed, move or remove in
either repository. No request was sent and nothing was paid.

**Rule of sprint 24, committed before measuring.** The sprint adds the job queue and keeps the vector
of a question; it is not meant to change what search, context or answers give. Once, at its end,
`python -m coderag.eval.parity run` measures the sprint's code from the caches (local index) and
`compare` puts it next to the last snapshot of sprint 23 (`data/out/s23/after`), with the same
meaning of *same* as the rule of sprint 22. *Same:* the sprint changed no result. *Any difference:*
its cause is looked for on the golden sets only and the code is corrected or the difference is
described; no setting is chosen or changed from these numbers.

**Result of sprint 24.** 22 files, 126,531 values, no difference (largest score difference 0).
No request was sent and nothing was paid.

**Rule of sprint 22, committed before measuring.** The four configurations of the held-out
evaluation are run from the caches twice with `python -m coderag.eval.parity`: before anything
changed (local index) and after (the sprint's code, the index copied to a Qdrant server), and the
two are compared value by value, together with the golden sets of FastAPI and click. Same means:
the same ranked hits (file, lines, name, kind) in the same order, the same measures, contexts,
answers and judge scores, and nothing paid; a raw search score may differ by at most 0.00001.
*Same:* server mode is accepted as equal to local mode. *Any difference:* its cause is looked for
on the golden sets only and fixed or described; a difference on the held-out set that stays
unexplained means server mode is not declared equal and the evaluation stays on the local index.
No setting is chosen or changed from these numbers.

**Result.** Of 126,531 values in 22 run files, one differs: the score of one hit of one FastAPI golden
question in sparse search, 65.51155090 locally and 65.51154 on the server. It is one step of a
32-bit float (7.6e-6 at this size), written with a decimal rounding that shows it as 1.09e-5, just over
the limit written above; the limit was not changed. The hits and their order, measures, contexts,
answers and judge scores are the same, and no held-out value differs, so server mode is accepted
as equal. Nothing was paid. (A first "after" run stopped in the golden ablation and never reached the
held-out set: see [notes/sprint-22.md](../notes/sprint-22.md), K11.)

## The second repository (`click.jsonl`, `click_notes.jsonl`)

10 questions, `c01`-`c10`, two of each type, about click (`data/repos/click`, tag `8.5.1`), with their
key points; a check that the pipeline works on a repository it was not built around
([reports/second-repo.md](../reports/second-repo.md)). No setting is chosen on them. One fresh
subagent wrote both files; it was told to read only the click clone, and its tool calls, read back
from the transcript, stayed there and in its output folder. The tool it runs in had put this
project's `CLAUDE.md`, the sprint instructions and recent commit titles into its context. The
instruction was that of `g01`-`g15` with these changes: two questions of each type, answers under
`src/click/` (at least 6) or `tests/` (at least 2), and `dependencies` meaning the helpers, classes
and settings a feature relies on (click has no `Depends`). `tests/test_click_set.py` checks every
file, symbol, line range, quote and term against the clone.

## The documentation set (`docs.jsonl`)

16 questions, `d01`-`d16`, that the English Markdown of a repository answers: 8 about FastAPI and 8
about click, of each 4 about installing and running (`install`) and 4 about how the pieces fit
together (`architecture`). The fields are `id`, `repo`, `type`, `question`, `expected` (a list of
`{file, heading}`: the section from that heading to the next one of any level answers it) and
`note`. `tests/test_docs_set.py` checks every file and heading against the clones. The set is used
to choose how documentation enters the context (below), so what it says about the chosen way
flatters it.

**Who wrote it (sprint 23).** A fresh subagent, told to read only the English documentation of the
two clones (`docs/en/docs/` and `README.md` of FastAPI, `docs/` and `README.md` of click) and no
release notes. Its report says it opened nothing else. It also says its session was not blank: the
tool it runs in had put this project's `CLAUDE.md`, the recent commit titles and excerpts of the
owner's messages, with the plan for this set, into its context. They hold no question, code or
result, and it says it did not use them. That is its word; its tool calls were not read back. The
16 lines are saved as it wrote them.

**Key points** (`docs_notes.jsonl`, sprint 23, for the check of answers below). Same format as
`answer_notes.jsonl`, but the lines are Markdown of the clones. A second fresh subagent wrote
them from the two clones' English documentation and the questions with their expected sections,
before any answer existed. All 62 points pass `verify_note`, and each was read beside its cited
lines; none was changed. **It was not blind to the project:** the tool it runs in had put
`CLAUDE.md`, the git status with recent commit titles and the owner's message that approves the
check and asks for its rule into its context. It saw no result and says it used none of this; its
tool calls were not read back.

## The rule for documentation in the context (sprint 23, committed before measuring)

Code and documentation are kept in separate collections. The documentation of a question is the
first 5 results of the same hybrid search (same fusion settings) in the documentation collection of
the repository; they may take at most 1,500 tokens, taken in the order of their rank, and a section
that does not fit is skipped.

Candidates:

- **A, off.** The context of a question holds code only, as today. Documentation only when asked.
- **B, gate.** When the best dense score (cosine) of the documentation is more than the best dense
  score of the code plus a margin, the documentation takes its share of the 8,000 tokens and the
  code is packed into the rest; otherwise as A. Every margin from -0.10 to 0.10 in steps of 0.01 is a
  candidate.
- **C, share.** As B with the gate always open.
- **D, extra.** The code context of A, unchanged, and the documentation on top of the 8,000 tokens.

Measures: for each of the 50 FastAPI golden and 10 click golden questions, which expected files and
expected symbols are in the context (a symbol is when a block of its file overlaps its lines). For
each of the 16 documentation questions, a **file hit** (a block of at least one expected file) and a
**section hit** (a block overlaps an expected section).

1. A candidate is dropped when any of the 60 code questions loses an expected file or symbol that A
   has in its context.
2. Of the others, the one with the most file hits wins; it must have at least 13 of 16. On a tie:
   more section hits, then fewer code golden questions whose context text changes, then B before C
   before D, and for B the larger margin.
3. No candidate that fits: A.
4. A winner other than A is then run once on the 25 held-out questions (contexts only). If any of
   them loses an expected file or symbol that A has, the default is A.
5. If the winner changes the context text of a golden code question, retrieval does not show that
   the answers stay as good: it becomes the default only after a check of answers that the owner
   approves with its estimate; without that, A.

Retrieval of the documentation alone (dense, sparse, hybrid; Hit@5, Hit@10, MRR) is reported as
well. It chooses nothing.

**Result** ([reports/docs_context.md](../reports/docs_context.md)). Steps 1-3 choose `extra`: the
code context unchanged and the documentation on top; no code question loses anything, 16 of 16 file
hits and 14 of 16 section hits. Step 4: on the held-out set nothing is lost. Step 5: the context text
of all 60 code questions changes, so the default stayed `off` until the owner approved the check of
answers below.

## The rule for making `extra` the default (sprint 23, committed before any answer of this check)

This is the check of answers of step 5. It compares two arms on the same questions: **off** (the
context of today) and **extra**. The answers are written by `claude-haiku-5-5` with the settings of
`rag ask`; the judge is `claude-haiku-5-5` with the rubric `j2`, and judges every answer twice. A
question's score in an arm is the mean of its two **correctness** scores, and its difference is
extra minus off. Answers and judgements already in the caches are used as they are.

Four sets: the FastAPI golden set (50), click (10), the held-out set (25) and the documentation set
(16, with the key points of `docs_notes.jsonl`, written and checked before any answer).

`extra` becomes the default only when **all** of these hold:

1. **Code questions, mean.** The mean difference is at least -0.10 on the FastAPI golden set, at
   least -0.20 on click (10 questions: one point on one question is already 0.10) and at least
   -0.10 on the held-out set. Each set counts on its own.
2. **Code questions, large drops.** At most **3** of the 85 questions of these three sets (taken
   together) drop by 2 points or more.
3. **Documentation questions.** The mean difference is at least +0.50.

If one does not hold, the default stays `off`. Groundedness, citations, context size and cost are
reported and decide nothing. The check is run once: no answer is made again to get another result,
and no threshold is changed afterwards. A question with no readable judgement in an arm is left out
of both and named; with more than two such questions in a set the rule does not hold.

**Condition 2 was changed before any answer was made**, at the owner's request: it read "no
question drops by more than 1 point", which the noise of writing and judging could fail on its own.
The 3 comes from the noise measured on saved golden and click runs (no held-out run was opened):

| Compared | Pairs | Differ by 1 | Differ by 2 or more |
|---|---:|---:|---:|
| one answer judged twice ([judge reliability](../reports/judge-reliability.md) and the click runs) | 120 | 20 | 0 |
| the answer written again, from the same context or one sharing 80% of its blocks | 12 | 3 | 0 |

Nothing of 2 points was seen in 132 pairs, which still allows a rate of up to 3/132 = 2.3% (95%),
half of it downwards. At that rate, noise alone gives more than 2 such drops among 85 questions 7%
of the time and more than 3 under 2% of the time: 3 is the smallest number that noise passes less
than once in twenty. The weak point: only 12 of the pairs vary the writing of the answer, so the
noise of writing may be larger than measured.

**Result** ([reports/docs_answers.md](../reports/docs_answers.md), $0.79). Every condition holds:
mean difference +0.11 on the FastAPI golden set, 0.00 on click, -0.02 on the held-out set, +1.78 on
the documentation questions; no code question drops by 2 points or more. **`CONTEXT_DOCS` is
`extra` by default** from here on.

## The cross-stack set (`cross_stack.jsonl`, `cross_stack_heldout.jsonl`)

Questions about user flows that run from the browser to the database, on three repositories with the
front end and the back end in one place. Written, checked and measured in sprint 27.

| Id | Repository | Commit | Front end | Back end | Data |
|---|---|---|---|---|---|
| `tempo` | [tempo](https://github.com/trevordavies095/tempo) (MIT) | `df63bad9902d697fdae1e257a8ca97d8f45232e3` | Next.js, TypeScript, `fetch` | ASP.NET Core, minimal API | EF Core |
| `openstudy` | [OpenStudy](https://github.com/OpenStudy-dev/OpenStudy) (MIT) | `e1d73643ef723b9bccfc0b2d3e3707b5cabf49ba` | React, TypeScript, `fetch` | FastAPI | SQL written by hand (psycopg) |
| `bucketwise` | [bucketwise-planner](https://github.com/solid-logic-studios/bucketwise-planner) (MIT) | `27ff33ad401dd8d2c565cf4f6009f418e512cb76` | React, TypeScript, `fetch` | Express | SQL written by hand (pg) |

The clones are under `data/repos/<id>`, with the line endings of the repository
(`core.autocrlf=false`), and are registered with the scope `all`.

- **Golden set:** 45 questions, 15 for each repository. It may be used to look for causes and to tune
  in later sprints.
- **Held-out set:** 24 questions, 8 for each repository, in a file of its own. In sprint 27 it is
  **not measured**: no search, context or answer is made for its questions. Only the questions
  themselves are checked against the clones. It is first used in sprint 32, by a rule committed
  before; the held-out rule at the top of this page applies to it.

Everything from here to *Results* was committed before any question was written and before anything was
indexed or measured.

### A question

One JSON object per line.

| Field | Meaning |
|---|---|
| `id` | `t01`..., `o01`..., `b01`... (golden); `th01`..., `oh01`..., `bh01`... (held-out) |
| `repo` | `tempo`, `openstudy` or `bucketwise` |
| `flow` | `register`, `login`, `create`, `list`, `view`, `update`, `delete` or `other` |
| `entry` | the request the flow goes through, as the server registers it: `POST /api/tasks` |
| `question` | one line of English, as someone who uses the product and has never seen the code would ask. No name of a file, class, function, variable, table or URL path |
| `required` | the places without which the chain cannot be told |
| `helpful` | places that add to the answer and that the chain does not need; may be empty |

A **place** is `{layer, file, symbol, start, end, quote}`: at most 60 lines of one file, the name of the
function, class, method, component or table that holds them, and a piece of one of these lines, word for
word. A file is in `required` or in `helpful` of a question, never in both. It may have one place in each
of two layers when it plays both parts (an endpoint that writes to the database itself).

| Layer | What belongs to it |
|---|---|
| `ui` | what runs in the browser: page, component, form, hook, client of the API |
| `api` | what receives the request on the server: route, handler, controller, request model, check of the session |
| `service` | what decides: rules, calculations, use cases, hashing, tokens |
| `data` | what reads or writes the store or says what is stored: repository, context, entity, query, SQL |

**Required** means: when the file is taken away, there is a gap between what the user does and what is
stored or shown, or a step of it cannot be explained. Generic parts every request shares (the start of the
application, the general request helper, styles, translations) are helpful at most, unless the question asks
about them. Every question has a required place in `ui`, `api` and `data`; `service` only when the flow
passes through one. Only files that are indexed can be expected.

- Every repository has at least one golden question for each of `register`, `login`, `create` and `list`.
- **No flow twice:** no two questions of a repository, golden and held-out together, have the same `entry`,
  and none shares 75 % or more of its required places (file and symbol) with another.

### Who writes, who checks

Writer, auditor and arbiter are separate `claude -p` sessions (`scripts/isolated_session.py`), each new,
with a system prompt of our own, the clone as the working directory and the tools Read, Grep and Glob inside
it. The prompts are in [cross_stack_prompts/](cross_stack_prompts/). None is told about retrieval settings,
results or the layers of this program's index.

1. **Writer.** Writes 23 questions for a repository with places and key points (3 to 5 each, format of
   `answer_notes.jsonl`). One golden question is fixed for each of the four mandatory flows (the first of
   that flow); of the others a random draw (seed 27) puts 8 into the held-out set and the rest into the
   golden set, so both come from the same writer in the same way.
2. **Mechanical check** (`coderag.eval.cross_stack`): the file is indexed, the lines exist, the quote is in
   them, the symbol is a name in these lines or a definition around them, no code name in the question. A
   wrong line number, symbol or quote is corrected against the clone and counted; nothing else is.
3. **Auditor.** Gets the questions only, not `entry`, `flow`, places or key points, and works out the
   chain on its own, in the same format, and says for each question whether it is clear.
4. **Arbiter.** Gets, for the files on which writer and auditor differ, both opinions without their
   authors, and decides with the definitions above; and checks every key point against its cited lines.

**When writer and auditor differ.** Decided file by file, by majority of the three:

- *required* when at least two of writer, auditor and arbiter say so;
- otherwise *helpful* when at least two name the file at all;
- otherwise it is left out.

The arbiter is asked about every file that exactly one of the two calls required. A file nobody
calls required is helpful when either names it (it does not enter the main measure). Layers are decided the
same way: a file belongs to a layer when at least two of the three put it there, and when no layer has two,
to those of the writer (of the auditor, when only the auditor names the file); the arbiter is therefore
also asked about the files both call required and put into different layers. (Changed before the first
audit: a file can play two parts, and the first wording let the arbiter name only one.) The lines are those of the writer when it has the place, otherwise the auditor's. A key point the arbiter
finds not shown by its lines is dropped; with fewer than 3 left the question is replaced.

**A question is replaced** by a new one of a new writer session, which goes through the same steps, when the
auditor calls it unclear; when writer and auditor have no required file in common in `ui` or none in `api`
(they understood different flows); or when a required place in `ui`, `api` or `data` is missing after the
decision. No question is replaced after the first measurement.

**Reported:** the share of files called required by at least one of the two on which they differ, and the
share of questions with at least one such file, for each repository and layer, before the arbiter; how it
decided; the corrections and the replaced questions.

### What is measured

Settings are the defaults of the program; none is changed in this sprint, whatever the result is. A low
result is a result.

**Contexts** (no answer needed), for the 45 golden questions:

- `today`: what `rag ask` gives: up to 8,000 tokens of code and up to 1,500 of documentation on top.
- `sections on top`: the same, and on top of it the first 5 results of the same hybrid search in the sections
  collection (YAML, JSON, SQL, other text), at most 1,500 tokens. The numbers are those of the documentation.
- `sections in the budget`: the same sections, but they take their tokens out of the 8,000 of the code.

For each of them:

| Measure | Definition |
|---|---|
| **Full chain** (the main one) | share of the questions whose context has a block of **every** required file |
| Connected chain | share of the questions whose context has, for every layer with a required place, a block of at least one required file of it |
| Files by layer | required files found and missed in `ui`, `api`, `service`, `data`; a file that counts in two layers counts in both |
| By lines | the three above again, where a place is found only when a block of its file overlaps its lines |
| Helpful files | found and missed; reported apart, never part of a chain |

**Why the layers add up to more than the files** (added in sprint 28; no number changed). The columns of
the layers count *places*, the column *All* counts *files*. 21 of the 238 required files play a part in two
layers of their question (9 as `api` and `data`, 2 as `api` and `service`, 10 as `service` and `data`), so the layers add up to 238 + 21 = 259. Of these 21
files 20 are in today's context, so 169 files found are 189 places found. By lines a file counts as found when
one of its places is: 148 files, 162 places. The full chain asks for every file and is the same either way.

Also reported: the same for the first 10 search results alone (what the graph and the filling of the budget
add); how many required files can be found only with the sections (they are in no other collection); the
context tokens; what the sections push out in `sections in the budget`. By repository and by flow as well.
No arm becomes the default: that decision is made in sprint 32.

**Answers**, for `today` only: written by `claude-haiku-5-5` as `rag ask` does, judged twice by
`claude-haiku-5-5` with the rubric `j2`; the score of a question is the mean of its two. Once: no answer is
made again to get another result.

**From memory:** the same model gets the same 45 questions with the name of the project and no context, and
is told to say so when it does not know. One judgement, correctness only, against the same key points. A
question with 3 or more is *possibly known*, and the correctness of `today` is reported with and without
these questions. The score cannot tell memory from a good guess about how such applications are usually
built, so it is an upper bound of what is known by heart.

### Results: how the questions came out

69 questions were written, 45 golden and 24 held out. The opinions of all three on every file are in
[cross_stack_review.jsonl](cross_stack_review.jsonl).

**Writer and auditor before the arbiter**, on the 69 questions as first written. A file counts when at least
one of the two calls it required; it differs when only one does.

| Repository | Files that differ | `ui` | `api` | `service` | `data` | Questions with a difference |
|---|---:|---:|---:|---:|---:|---:|
| `tempo` | 47 of 139 (34%) | 31% | 8% | 40% | 31% | 21 of 23 |
| `openstudy` | 20 of 121 (17%) | 6% | 12% | 17% | 31% | 15 of 23 |
| `bucketwise` | 29 of 132 (22%) | 43% | 11% | 14% | 0% | 20 of 23 |
| together | **96 of 392 (24%)** | 27% | 10% | 26% | 23% | **56 of 69** |

In the 69 questions as they stand it is 93 of 393 files (24%) and 54 of 69 questions; both required a file but
put it into different layers 11 times.

**The arbiter** on these 93 files: of the 79 only the auditor required, 38 became required and 41 helpful; of
the 14 only the writer required, 11 became required and 3 helpful. The auditor asks for more files than the
writer; half of what it adds held.

**Key points:** the arbiter found 38 of 297 not shown by their lines; they were dropped.

**Mechanical corrections** in the 69 as they stand (line numbers, quotes, symbols, never a file or a role): 15
places of the writers, 8 of the auditors, 8 key points. Two were made by hand: the lines of one key point, and
the symbol of an e-mail template, which has no name of its own.

**Replaced: 5 questions**, each before anything was measured, each by a question in the same position:

| Repository | Replaced | Why | Now |
|---|---|---|---|
| `openstudy` | setting the details of an exam | unclear to the auditor | `PATCH /api/courses/{code}` |
| `bucketwise` | uploading a picture for the profile | no required file in common in `api` | `POST /auth/logout` |
| `tempo` | importing a run | 2 key points left | the same request, asked anew |
| `tempo` | changing the shoe of a run | 2 key points left | `DELETE /shoes/{id:guid}` |
| `tempo` | importing a large archive | 2 key points left | `GET /stats/relative-effort` |

The writers of the replacements were told which requests were taken. The one for `tempo` was told that the
first question is a `create` flow and, in addition to the prompt, that the lines of a key point "must show
everything the sentence says".

## The front-end adapter: labelled calls and the rule of its links (sprint 28)

Committed before a call was labelled, before the adapter was written and before anything was measured.

### Labelled API calls (`api_calls/`)

What the extractors find is compared with calls labelled by reading the code. No repository of the test set, and
not `booklogr`, is embedded.

| Set | Repository | Commit | Client |
|---|---|---|---|
| development | `tempo`, `openstudy`, `bucketwise` | as above | `fetch` behind wrappers of the project |
| development | [booklogr](https://github.com/Mozzo1000/booklogr) (Apache-2.0) | `af82e44c220f02ba6d7bfb89b8c4b040ea554550` | `axios`, URLs made by a function |
| **test** | [easy-quick-form](https://github.com/SahinurDEV/easy-quick-form) (MIT) | `3950a7a0beb99758e3de69a509d48c7875c0224e` | `axios` instance with a `baseURL` in a file of its own |
| **test** | [HireNest-job-portal](https://github.com/rohanul-haque/HireNest-job-portal) (MIT) | `488a245a955b8bb660c7500cf06a4fda746516b4` | the same, `@/` aliases |

- **Development set:** labelled by the session that writes the extractors, before they exist. It may be looked at while they are written.
- **Test set:** labelled by isolated `claude -p` sessions (`scripts/isolated_session.py`, the subscription, no API
  key): two label on their own, a third decides where they differ without knowing who said what. The session
  that writes the extractors sees neither the code of these repositories nor their labels until the one
  measurement. **Nothing is corrected in the extractors because of the test set.**

**What is labelled.** Every request written in a file of TypeScript or JavaScript that is not a test. One label
for each *call site*: the place where the code says which request it wants.

- A call of `fetch`, `axios`, an axios instance or another HTTP client with a URL of its own is a site. When the
  project has a function of its own that sends the request (`request(path, method)`, `api.get(path)`), the sites
  are the calls of that function that say the path; the call inside it, whose URL is a parameter, is
  labelled `wrapper` and has no path.
- `path`: as the browser asks for it, with the base of the client when it is written, also when it is only the fallback of
  an environment variable; a base that is not written is left out. Every variable part is `{}`; no
  query string, no `/` at the end. `null` when the whole URL is computed elsewhere.
- `host`: scheme and host when they are written, else `null`.
- `method`: upper case, `GET` when none is given; `null` when it cannot be read.
- A site that can ask for two different paths or methods has a label for each.

**How it is scored.** A label and an extracted call belong together when they are in the same file and the line of the label is in the
lines of the call; each is used once. A call is **right** when method and path are those of the label.

| Measure | Definition |
|---|---|
| **Precision** | right calls among the extracted calls that name a path |
| **Recall** | right calls among the labels with a path |
| Left open | labels with a path whose call was found without one: kept, not resolved |
| Dropped | labels with a path for which nothing was given at all |

Method and path are also reported apart, and so are the labels without a path and the wrappers.

**How the labels came about.** Development: 216 (tempo 66, openstudy 68, bucketwise 35, booklogr 47), labelled by
one session. Test: 100, of which 92 name a path.

| Repository | First session | Second session | Places agreed / differing | Labels | with a path |
|---|---|---|---|---|---|
| easy-quick-form | 40 | 36 | 35 / 4 | 40 | 34 |
| hirenest | 60 | 60 | 57 / 2 | 60 | 58 |

The third session decided all six places for the first; it was told both answers in alternating order. No label was
malformed and every quote stands on its line. The session that writes the extractors has seen these
counts and nothing else.

**Goal for the test set: precision 95%, recall 80%.** It is a goal and stops nothing. When one is missed, the
kinds of errors are reported and noted for sprint 30, and the extractors stay as they are.

**Result** ([test](../reports/eval/api_calls/test.md), [development](../reports/eval/api_calls/development.md); extractors
as of `cfaed6b`). **Recall reaches its goal, precision misses it by far.**

| Set | Precision | Recall | Left open | Dropped |
|---|---|---|---|---|
| development | 203/204 (99.5%) | 203/204 (99.5%) | 0 | 0 |
| **test** | **82/141 (58%)** | **82/92 (89%)** | 6 | 1 |
| easy-quick-form | 25/27 (93%) | 25/34 (74%) | 6 | 1 |
| hirenest | 57/114 (50%) | 57/58 (98%) | 0 | 0 |

The development set says little: the session that labelled it wrote the extractors. The first run of the command ended in an
error while it wrote the record, before it showed a number; the writing was corrected, not the
extractors, and the set was measured with the next run.

| Errors | Kind |
|---|---|
| 55 calls too many | hirenest has one client whose base is `/api/backend` in the browser and the server's own address elsewhere (`typeof window`). Every call was given with both; the labels have the one of the browser |
| 1 call too many | the same kind: a proxy whose path is empty in one of two cases |
| 6 left open, 2 wrong paths | the path is a property of a React component, and the place that uses the component says it (`<Form path="..." />`). Only the calls of functions are followed |
| 1 dropped | a parameter with a default (`formType = "add"`) was read as always having it, so the second of two requests is missing |
| 1 wrong method | `method: request.method` was read as `GET` |

So 56 of the 59 wrong calls are a second base for a call whose first one is right. That explains the number and does not change
it: whoever matches calls with endpoints gets two addresses for each of those calls. All of these are noted for sprint 30.
**The test set is used up**: it was seen while this was written, and cannot measure these extractors blind again.

### May the new links enter the context?

The adapter reads the TypeScript and JavaScript of the scope `all` in any case, and its calls, components,
routes and links stay in the graph for sprint 30. What is decided is a setting, `CONTEXT_LINKS`: which edges the context
follows from these files.

- `names`: the edges of the basic reader (sprint 26), as in the baseline of sprint 27. The chunks of the adapter
  are those of the basic reader, so the contexts must then be **byte for byte** those of
  `reports/eval/cross_stack/contexts.json`; a test and a run check it.
- `resolved`: the edges of the adapter, in the order they are written.
- `requests`: the same edges, those to a function that sends a request and to a hook first.

Measured are the contexts of the 45 golden questions, arm `today`, defaults otherwise. An arm **passes** when all of
these hold:

1. at least 10 of 45 full chains and at least 169 of 238 required files;
2. `ui`: at least 90 of 101 files, and **at least 80 of 101 by lines** (the baseline is 75; two arms and three rounds are six
   tries, so one more place would prove nothing);
3. `api`, `service` and `data` each lose at most 1 file (at least 31 of 53, 33 of 48, 32 of 57).

Of two arms that pass the one with more `ui` places by lines wins; on a tie the one with more `ui` files, then `resolved`.
**The winner becomes the default of `CONTEXT_LINKS`. When none passes, the default is `names`:** the adapter
stays on, only the context keeps to the baseline. At most three rounds are measured, each recorded with its
numbers in the sprint notes; between them the cause of a loss may be looked for on this golden set. The held-out set of
sprint 27 is not used, so a winner is provisional until sprint 32 confirms it there. No answer is written: the
budget for the Claude API is $0, so correctness is not measured again.

**Result** ([report](../reports/front_links.md)). `names` gave the baseline byte for byte. **No arm passed in two rounds, so
the default of `CONTEXT_LINKS` stays `names`**; the links are in the graph and can be followed by setting it.

| | At least | `names` | `resolved` | `requests`, round 1 | `requests`, round 2 |
|---|---:|---:|---:|---:|---:|
| full chains (45) | 10 | 10 | 10 | 10 | 11 |
| files (238) | 169 | 169 | 169 | 169 | 172 |
| ui files (101) | 90 | 90 | 91 | 91 | 93 |
| **ui by lines (101)** | **80** | 75 | 74 | 74 | **75** |
| api files (53) | 31 | 32 | 31 | 31 | 31 |
| service files (48) | 33 | 34 | 34 | 34 | 34 |
| data files (57) | 32 | 33 | 33 | 33 | 34 |

- **Between the rounds** one thing was changed: in `requests` a hook that sends nothing (`useDocumentTitle`) stood
  level with one that does (`useSignup`). Now what sends a request comes first, then the other hooks.
- **Why there was no third round.** The places still missing are not linked to any of the ten results, or the
  results fill the budget before the link is reached, or a component calls several functions that send requests and only
  the question says which one is meant. Order alone settles none of these; the budget, the number of chunks for
  each result and a choice by the question are outside this rule.
- **A cost of the links:** a function of an object (`api.login`) is shown with the chunk it stands in, which can be large and
  push other code out.

### FastAPI and click

Both stay in the scope `adapters`, which is Python and Markdown whatever adapters there are. At the end
`python -m coderag.eval.parity run` (local index, caches) is compared with the snapshot of sprint 27
(`data/out/s27/parity-after-3`), with the meaning of *same* of the rule of sprint 22, and the makers
(`python -m coderag.eval.makers`) with a dump made before the first change (`data/out/s28/makers-before`). New tables of
the graph are allowed there only when they are **empty** for both repositories; `rag index --dry-run` must have nothing to do.
*All the same:* the sprint changed no result. *Any difference:* its cause is looked for in the makers and on the
golden sets only and the code is corrected; nothing is indexed again to make it go away.

**Result: all the same.** 126,531 values, 0 differences; 40,115 lines of the makers, 0 files differ; the new tables are empty for
both; `rag index --dry-run` has nothing to do.

## The C# adapter: labelled endpoints, registrations and data access (sprint 29)

Committed before anything was labelled, before the adapter was written and before anything was measured.

### The repositories

| Set | Id | Repository | Commit | Back end |
|---|---|---|---|---|
| development | `tempo` | [tempo](https://github.com/trevordavies095/tempo) (MIT) | `df63bad9902d697fdae1e257a8ca97d8f45232e3` | minimal API |
| development | `ecommerce` | [ecommerce-api-dotnet](https://github.com/evangelosvlachos96-dotcom/ecommerce-api-dotnet) (MIT) | `3eb96979dc8ea9d60a9b9f4f69e1ed8f5320c889` | controllers |
| development | `boilerplate` | [core-webapi-boilerplate](https://github.com/mak-thevar/core-webapi-boilerplate) (MIT) | `bb587026b95a3d20a0edd2ada288de952fe0104d` | controllers, `Set<T>` |
| **test** | `worxforge` | [WorxForge](https://github.com/itworx/WorxForge) (MIT) | `f84479e7603990d058ac3ff7edccdb26038ff9cc` | minimal API, several projects |
| **test** | `rescuelink` | [RescueLink](https://github.com/ismailbarankarasu/RescueLink) (MIT) | `120f6278d41be7c0640043e4d06a8cfe1bbd1a83` | controllers, several projects |
| **test** | `university` | [University_Housing_System](https://github.com/Dev3amer/University_Housing_System) (MIT) | `34d049b3697ccb5cc11001052a2d440df26df126` | controllers, `Set<T>`, several projects |

Only `tempo` is indexed; no other is embedded or registered. The test repositories were chosen by counting patterns in their
files (`[HttpGet`, `MapGroup(`, `AddScoped<`, ...); no line of them was shown to the session that writes the adapter. WorxForge
had been a candidate of sprint 27.

- **Development set:** labelled by the session that writes the extractors, before they exist. It may be looked at
  while they are written.
- **Test set:** as in sprint 28: for each repository two isolated `claude -p` sessions (`scripts/isolated_session.py`, the
  subscription, no API key) label on their own and a third decides where they differ, without knowing who said what. The
  session that writes the extractors sees counts only until the one measurement. **Nothing is corrected in the extractors
  because of the test set.** When the subscription reaches its limit the labelling waits; it never goes to the API.

### What is labelled

The definitions the labellers get, word for word, are in [aspnet/prompts/](aspnet/prompts/): `endpoints.md` for endpoints
and registrations, `data_access.md` for data access. In short:

- **Endpoint:** one label for each method and whole path an action or a `Map...` call answers. Two addresses that are both really
  served are two endpoints. An action that only a conventional route pattern reaches has no path and is reported apart.
- **Registration:** one label for each call that registers a type in the container, with key, provider and lifetime.
- **Data access:** one label for each place that names a set of an Entity Framework context (`db.Users`, `Set<T>()`, a field that
  holds one) or hands an entity to the context (`db.Add(user)`), with operation (`read`, `write`, `delete`) and entity.
  In a generic class whose entity is the type parameter the entity is `null`.
- Reported apart and in no goal: `DbSet` declarations, `SaveChanges`, SQL given to the database directly, and **calls of generic classes**:
  `_users.GetByIdAsync(id)` on an `IRepository<User>`, where the set is in the generic class and the entity only at the call.

**Endpoints and registrations are labelled in every file** that is not a test. **Data access is labelled in a random
sample of files**, and precision and recall are computed in these files only.

### The sample for data access

For each repository, from the `.cs` files the program reads that are neither tests nor migrations:

- **Two strata, told apart by a pattern and not by reading.** *Likely*: the file matches
  `DbSet<`, `.Set<`, `SaveChanges`, a class with a base `...DbContext`, or a member of something called `...context` or `...db`
  (`LIKELY` in `coderag.eval.aspnet`). *Rest*: every other file; those with data access the pattern does not see, and those without any.
- **20 files of each stratum**, or all when it has fewer: the 20 with the smallest SHA-256 of `29:<repo>:<path>`. The list is
  [aspnet/sample.json](aspnet/sample.json), committed before the first label.

**Why 20 and 20.** Counting patterns gives 29, 30 and 24 likely files with about 350 uses together, so 60 of the 83 likely files should
hold some 250 labels. Uses in one file resemble each other; taking 250 as worth 125 independent ones, a share near 80% is known to
about ±7 points (95%), enough to tell a result 10 points away from its goal. Taking every likely file would gain about one point.
The 60 files of the rest are there for what the pattern misses and for facts found where there are none: if none of them has a
use, fewer than 5% of such files do (rule of three). A simple random sample of 40 files would hold 2 or 3 likely ones.

The sample takes likely files far more often than others, so the numbers are also given weighted: each file counts as many times as its
stratum has files for each one drawn. The goals are about the plain numbers.

### How it is scored

A label and a record belong together when they are in the same file and the line of the label is in the lines of the record; each is used
once. Records of other files (tests; for data access, files outside the sample) are left out.

| Concept | Right when the same | Precision, goal | Recall, goal | Apart |
|---|---|---:|---:|---|
| Endpoint | method and whole path, without regard to case | 95% | 90% | name of the handler |
| Registration | key and provider, without namespaces | 95% | 90% | lifetime |
| Data access | operation and entity | 90% | 80% | collection |

- **Precision:** right records among the records that name an answer. **Recall:** right records among the labels that name one. An answer is a
  path, a key or provider, an operation.
- **One record for one endpoint or registration.** What is uncertain is a list of candidates in the same record. A record whose own answer
  is wrong while a candidate is right counts as wrong and is also reported as *among the candidates*.
- *Left open:* found, but without an answer, with the reason that was given. *Dropped:* nothing was given.
- An entity that is a type parameter is right when the record leaves it empty.
- Uses on one line with the same operation and entity count once, in the labels and in the records.

The goals stop nothing. When one is missed the kinds of errors are reported and the extractors stay as they are.

### How the labels came about

Development, by one session: 105 endpoints, 72 registrations and 172 uses of a set (142 of them in `tempo`); beside them 13 calls of generic
classes, 22 declarations, 54 `SaveChanges` and 8 pieces of SQL. Test, by two isolated sessions for each repository:

| Repository | Endpoints and registrations, first / second | Data access, first / second | Places that differ | Labels |
|---|---|---|---:|---|
| `worxforge` | 86 / 86 | 136 / 136 | 0 | 57 endpoints, 28 registrations, 1 scan; 111 uses, 23 `SaveChanges`, 2 SQL |
| `rescuelink` | 51 / 51 | 40 / 40 | 0 | 28 endpoints, 23 registrations; 24 uses, 15 `SaveChanges`, 1 SQL |
| `university` | 172 / 172 | 99 / 99 | 0 | 102 endpoints, 70 registrations; 31 uses, 7 calls of generic classes, 37 declarations, 18 `SaveChanges`, 6 SQL |

- **The two sessions never differed, so the third had nothing to decide.** Because that was not expected it was checked without showing a label:
  the sessions are separate ones with other tool calls and other quotes, and the comparison finds labels that are made wrong on purpose. Both sessions
  are the same model with the same definitions, so this says that the definitions leave little open, not that every label is right.
- The sample holds 166 uses, fewer than the 250 the size was reasoned with: a share near 80% is then known to about ±9 points, not ±7.
- No API key was used. Three sessions opened a file outside the clone: the stored output of their own search in the clone, which was too long
  to be shown at once. Nothing else was read there, so their answers count.

### How far the links of `tempo` reach

For each of the 15 golden questions of `tempo` the walk starts at the endpoint its `entry` names, at the function that answers, and
follows the links of the graph breadth first:

- **call:** a call to a definition it was resolved to, extension methods and constructors included;
- **container:** the same call to the method of the class that the registrations give for the interface, in the same step;
  with several candidates to each of them;
- **data:** from a use of a set to its entity and to the context that holds it.

A step is one link. Asked for are the required files of the layers `service` (19) and `data` (18), counted per question:
in how many steps a definition in the file is reached (**file**), and a definition that overlaps the required
lines (**lines**). **Step 0 is reported apart:** 9 of the 18 data files are the file of the endpoint itself. How many
files the walk has reached after each step is given too, because a walk that reaches everything says nothing.

Everything not reached gets one cause, found by reading the code: *open call* (a call on the way was not resolved, with its reason),
*framework* (nothing in the repository calls it: middleware, events, configuration), *no link* (used without a call: a type, a constant), or
*adapter* (the link is in the code and the adapter misses it). `tempo` is in the development set and the golden set may be used to look for
causes, so the result flatters the adapter. It is a report without a goal. The last run is made with the extractors as they were
measured on the test set.

### Results

Extractors as of `099073b`, frozen before the measurement ([test](../reports/eval/aspnet/test.md),
[development](../reports/eval/aspnet/development.md)). The test set was measured once. **Every goal is reached.**

| Concept | Development, precision / recall | **Test, precision / recall** | Goal |
|---|---|---|---|
| Endpoints | 105/105 / 105/105 | **187/187 / 187/187 (100% / 100%)** | 95% / 90% |
| Registrations | 72/72 / 72/72 | **121/121 / 121/121 (100% / 100%)** | 95% / 90% |
| Data access | 172/172 / 172/172 | **166/166 / 166/166 (100% / 100%)** | 90% / 80% |

Weighted by the strata the numbers are the same. Apart, on the test set: calls of generic classes 7/7, declarations 37/37, places with
`SaveChanges` 56/56 and with SQL 9/9 (for these two only whether they were found). Two registrations have no whole answer, with a reason: one `scan`
of an assembly and one `factory`. Seven uses have no entity because it is a type parameter, as labelled.

**No error at all was not expected, so the measurement itself was checked** (afterwards, changing nothing):

- Other code than the scorer's compared the raw records with the raw labels, file by file: the same result.
- Records made wrong on purpose are counted as wrong (17 of 17), and records left out as dropped.
- A text search that uses neither labels nor adapter (`.MapGet(`, `[HttpGet`, `.AddScoped`, `context.Users`, ...) found no line in the
  test repositories without its record.

**What the result does not say.** Three repositories, each written in one style: 187 endpoints are not 187 independent cases. They do have
routes from constants of another project (`university`), registrations in extension methods and mediators; none has a controller that only a
conventional route reaches, a base controller with actions of its own or a group in a group. The
development repositories were labelled by the session that wrote the extractors, and the labellers are the same model as that session, so
what both misread the same way does not show. Code that gives an address in a way not seen here is expected to be left open, which
the tests check with small examples only. **The test set is used up**: it was looked at after the measurement.

**Mediators.** The development repositories have none, so only a fixture tried them. `rescuelink` has them everywhere: all of its 28 endpoints answer through
`_sender.Send(...)`. Of its 31 calls to a mediator outside the tests 30 lead to the one handler of the message, all checked against the code; one, `Publish` of an event
whose type is not known there, stays open with the reason `mediator`. This was counted after the measurement and is in no goal.

**Reachability** ([report](../reports/eval/aspnet/reach.md), graph of `tempo` as indexed). All 15 endpoints are found. Required files reached, by steps:

| Links | Layer | 0 | ≤ 1 | ≤ 2 | ≤ 3 | ≤ 4 | Files reached altogether, median, at 1 / 2 / 3 steps |
|---|---|---:|---:|---:|---:|---:|---|
| calls | service (19) | 0 | 13 | 17 | 18 | 18 | 4 / 5 / 5 |
| calls | data (18) | 9 | 14 | 15 | 16 | 17 | |
| calls and data | service (19) | 0 | 13 | 17 | 18 | 18 | 6 / 19 / 20 |
| calls and data | data (18) | 9 | 15 | 16 | 17 | 18 | |

By lines 17 of 19 and 17 of 18, within 5 steps. Three places are missing and none because of the adapter or an open call: `JwtService` for
registering (*no link*: the page calls login afterwards), `OnModelCreating` (*framework*: Entity Framework calls it) and the calculation of the best efforts
(*no link* from the endpoint that reads the stored results). The links of data bring one file more and, from the second step on, about four times as many files to
choose from: the context class leads to every entity.

### What must not change

- The chunks of C# stay those of the basic reader, and `CONTEXT_LINKS=names` stays the default and follows its links in C# too: the contexts
  of the 45 golden questions must be **byte for byte** those of `reports/eval/cross_stack/contexts.json`.
- FastAPI and click: at the end `python -m coderag.eval.parity run` (local index, caches) is compared with the snapshot of sprint 28
  (`data/out/s28/parity-after`), with the meaning of *same* of the rule of sprint 22, and the makers with a dump made before
  the first change (`data/out/s29/makers-before`). New tables are allowed there only when they are empty for both
  repositories; `rag index --dry-run` must have nothing to do. *Any difference:* its cause is looked for in the makers and on the golden sets
  only and the code is corrected; nothing is indexed again to make it go away.
- `cross_stack_heldout.jsonl` is not used.

**Result: all the same.** The 45 contexts are byte for byte the same. FastAPI and click: 126,531 values, 0 differences; 40,115 lines of the makers,
0 files differ; the new tables are empty for both; `rag index --dry-run` has nothing to do.

## The universal linker: calls, whole paths, SQL and links (sprint 30)

Committed before the test repositories were chosen, before anything was labelled, before any code was written and before anything was
measured. The sprint has two stages. Stage 1 makes the links; stage 2, which starts only when the owner has seen the results of
stage 1 and agrees, tries to bring the chain into the context.

### The repositories

| Set | Repositories | For |
|---|---|---|
| development | `tempo`, `openstudy`, `bucketwise` (golden set of sprint 27) | everything |
| development | `booklogr`, `easy-quick-form`, `hirenest`, `worxforge` (seen in sprints 28 and 29) | calls, proxies, links |
| **test** | `shop-pulse`, `financetracker`, `netshield` (below) | everything |

**How the test repositories are chosen.** By a program that prints counts only; no line of them is shown to the session that writes the
extractors. Each has:

- a front end in TypeScript or JavaScript that calls a back end in the same repository, with 25 to 250 lines that look like a request;
- at least 20 lines that look like an endpoint, in a framework that has an adapter (FastAPI, ASP.NET);
- no endpoints written as route files of the front end itself (`app/**/route.ts`, `pages/api/`): nothing reads them, so
  they would measure a missing adapter and not the linker;
- a licence that allows its lines to be quoted (MIT, Apache-2.0, BSD), and no part in an earlier sprint.

**One has a FastAPI back end with SQL written by hand, one an ASP.NET back end.** The third has a FastAPI back end; one whose TypeScript holds SQL
too is preferred. Where none is found SQL in TypeScript is not measured blind, and the report says so.

**The three that were chosen** (added in a second commit, after the criteria above and before the first label). Of 336 candidates found by searching for
names of frameworks, 5 have FastAPI, SQL by hand and no ORM, and 8 have ASP.NET. From each of these two lists the one with the smallest SHA-256 of
`30:<owner>/<name>` was taken, and as the third the one of the other four with the most lines that look like a request.

| Id | Repository | Commit | Requests | Endpoints | SQL, in files |
|---|---|---|---:|---:|---:|
| `shop-pulse` | [shop-pulse](https://github.com/XXm222/shop-pulse) (MIT) | `a3a080b089f158e0d14de4af1c26874cafe5f3c8` | 42, `fetch` | 57, FastAPI | 339 in 27 |
| `financetracker` | [FinanceTracker](https://github.com/loganthompson96/FinanceTracker) (MIT) | `89bf86f5f98b71dc01d68cebb9aa0ecaac81c745` | 49, a client | 55, ASP.NET | none |
| `netshield` | [NetShield-AI](https://github.com/SailakshmiGudipati/NetShield-AI) (MIT) | `963aaf4a9a17cf49c952e483c687d950f95c2c03` | 95, a client | 89, FastAPI | 265 in 29 |

The numbers are counts of patterns, not of labels. **No candidate had FastAPI and SQL in TypeScript and met the other criteria** (the nearest has 17 endpoints), so SQL in
TypeScript is not measured blind: only on `bucketwise`, which is in the development set.

- **Development set:** the endpoints of `openstudy` are labelled by the session that writes the extractors, before they exist; the SQL of `openstudy` and `bucketwise` by one isolated
  session each. It may be looked at while they are written.
- **Test set:** as in sprints 28 and 29: two isolated `claude -p` sessions for each task (`scripts/isolated_session.py`, the subscription, no
  API key) label on their own, a third decides where they differ without knowing who said what. The session that writes the extractors sees
  counts only until the one measurement. **Nothing is corrected in the extractors because of the test set.** When the subscription
  reaches its limit the labelling waits; it never goes to the API.

### What is labelled

The definitions the labellers get, word for word, are in [links/prompts/](links/prompts/). In short:

- **API call:** as in sprint 28, but **one label for each call site**. `method` and `path` are what the browser asks for. When the code can ask for
  other addresses at the same place (a condition, a parameter with a default, a base for the server), they are listed in `others`: the
  first one written is the answer.
- **Link:** in the same label, the endpoints of this repository that answer the call, as file and line of the decorator, attribute or
  `Map...`; with none the reason: `external` (another server), `missing` (the server is here and has no such endpoint) or `unknown` (the code does not say).
- **Python endpoint:** one label for each method and whole path FastAPI serves, with the prefixes of its routers, of every `include_router` and of mounted
  applications. A route on a router that is included nowhere is labelled `unserved` and reported apart.
- **SQL:** one label for each table and operation (`read`, `write`, `delete`) in one text of SQL that is given to the database. `INSERT`, `UPDATE`, `MERGE` and
  `REPLACE` write, `DELETE` and `TRUNCATE` delete, everything else that names a table reads it; an upsert is one `write`. The name of a `WITH` part is
  no table. `null` when the name is a variable. Not labelled: `CREATE`, `ALTER`, `DROP`, and queries made by an ORM or a query builder.

Calls, links and endpoints are labelled in every file that is not a test. **SQL is labelled in a sample**, and its precision and recall are computed in these files
only. For each repository with SQL by hand, from the files in Python, TypeScript and JavaScript that are neither tests nor migrations: 20 files that hold
something like SQL (`LIKELY_SQL` in `coderag.eval.links`) and 20 of the rest, or all when there are fewer; those with the smallest SHA-256
of `30:<repo>:<path>`. The list is committed before the first label. The reasons for the two strata and their size are those of sprint 29.

### The labels (added when they were made, before the extractors for Python and SQL were written)

| Set | Repository | Calls | of them wrappers | Links | External | Endpoints | SQL |
|---|---|---:|---:|---:|---:|---:|---:|
| **test** | `shop-pulse` | 127 | 21 | 80 | 35 | 81 | 298 |
| **test** | `financetracker` | 65 | 2 | 64 | – | – | – |
| **test** | `netshield` | 97 | 1 | 102 | – | 89, one of them on a router that is not included | 168 |
| development | `openstudy` | – | – | – | – | 75 | 50 |
| development | `bucketwise` | – | – | – | – | – | 66 |
| golden, the endpoint only | `tempo` | 66 | 1 | 65 | – | – | – |
| golden, the endpoint only | `openstudy` | 68 | 5 | 62 | 1 | – | – |

Two sessions labelled each part of the test set. They agreed at 839 of the 847 places; 8, all in `shop-pulse`, went to an arbiter, who took the first label 7 times and none once. Files:
[links/test_call.jsonl](links/test_call.jsonl), [test_endpoint.jsonl](links/test_endpoint.jsonl), [test_sql.jsonl](links/test_sql.jsonl), and the same for `development` and `golden`.

**Ten of the first eighteen sessions were thrown away and run again.** The script that maps a clone to a drive letter did not free the letter, so the later sessions read the clone of an earlier one. It was seen
because one of them wrote that its files were not there; the files each session had opened were then compared with the clones. The script now compares the commit under the letter with the pinned one before it starts. Four
sessions that the usage limit of the subscription cut off were run from the start as well; nothing of them was used.

### How it is scored

A label and a record belong together when they are in the same file and the line of the label is in the lines of the record; each is used once.

| Concept | Right when the same | Precision, goal | Recall, goal |
|---|---|---:|---:|
| API call | method and path | 95% | 80% |
| Python endpoint | method and whole path | 95% | 90% |
| SQL | operation and table, without schema and case | 90% | 80% |

- **Precision:** right records among the records that name an answer. **Recall:** right records among the labels that name one.
- **One record for one call.** Its other addresses are candidates in the same record. A record whose own answer is wrong while a candidate is right counts
  as **wrong** and is also reported as *among the candidates*.
- *Left open:* found without an answer, with the reason that was given. *Dropped:* nothing was given.

**How a record is read** (added when the measuring program was written, before the test set was measured):

- The repositories are read as `rag index` reads them in the scope `all`, with their secrets masked. What the program does not read, or cannot parse after masking, counts as *dropped*.
- A FastAPI route whose beginning is not known (`prefix_complete` false) does not say its whole path: it is *left open* with the reason `prefix`, also when the part it gives happens to be all of it.
- The endpoint of a link is the lines of its record: the decorator, the attribute or the `Map...` call.
- `python -m coderag.eval.links test` refuses to run twice, and to run on extractors that are not committed.

| Link | Definition | Goal |
|---|---|---:|
| **Wrong links** | links of calls with the status `matched` that the label does not have, among all links of such calls | at most 2% |
| **Found** | labelled links that a call with the status `matched` has, among all labelled links, also those of calls whose path the extractor leaves open | at least 90% |

The unit is one call and one endpoint, so a call that really asks for two addresses has two links. A call with the status `ambiguous` counts as not
found. Given apart: how often the right endpoint is among its candidates, the links found among the calls whose method and path are right (that is the linker
alone), and a table of the reasons given against those labelled.

**The rate of wrong links is measured on the golden repositories too:** one isolated session gets every call of `tempo` and `openstudy` as file, line and quote and names
the endpoint that answers it. Where it differs from the linker the code is read, and each such place is listed. `bucketwise` has no endpoints (no
adapter for Express), so there is nothing to be wrong: all its calls must be `unmatched` with the reason `no_endpoints`.

The goals stop nothing. When one is missed the kinds of errors are reported and the extractors stay as they are.

### What the linker is allowed to know

It reads the records of the contract (calls, endpoints, mounts, proxies) and never the name of a language, a framework or a client. A test gives it an adapter of an
invented language that is in no list of the linker; its calls and endpoints must be linked without a change there. It says one of three things about a call:

| Status | When |
|---|---|
| `matched` | the address the browser asks for leads to one endpoint, and every other address of the call to one or to none |
| `ambiguous` | several endpoints fit equally well, or one fits only with a beginning of the path that no other call supports: they stay as candidates |
| `unmatched` | with the reason `no_endpoints` (no adapter gives endpoints here), `external` (another server), `open` (the path is not known, with the reason of the call), `method` (the path exists for other methods) or `missing` (no endpoint has the path) |

A fixed path goes before one with a parameter. Case does not count. Calls inside a wrapper, whose path is a parameter, are counted apart.

### How far the links lead from the front end

For each of the 45 golden questions the walk starts at the first `ui` place of `required`: in all of them the component or handler where the user begins. It
follows resolved calls and references with what can run behind an interface, the link from a call to its endpoint (`matched` only), and the links of data.

- Asked for are the required files of `service` (48) and `data` (57), for each repository, by file and by lines.
- **Steps are counted from the endpoint, as in sprint 29, and step 0 is reported apart:** the file of the endpoint itself. How many questions reach the endpoint of
  their `entry` from the front end, and in how many steps, is given beside it.
- Any endpoint the front end leads to counts (a page that signs in after registering). How many there are, and how many files are reached
  after each step, is given too: a walk that reaches everything says nothing.
- Everything not reached gets one cause, found by reading the code, as in sprint 29.

The golden set may be used to look for causes, so the numbers flatter the linker. It is a report without a goal; the owner decides about stage 2 with it.

**Typed fields.** `this.repo.save()` in TypeScript leads to the class its type names, and through an interface or an abstract class to the class that implements it: to the
one there is, or to all of them as candidates; classes of tests and mocks are no candidates for other code. Reported is how many of the 141 calls of
`bucketwise` that are open today (`this.<field>.<method>()` with the reason `local`) reach a real class.

### Results of stage 1

Extractors and linker as of `12ee98e`, frozen before the measurement ([test](../reports/eval/links/test.md), [development](../reports/eval/links/development.md),
[golden](../reports/eval/links/golden.md)). The test set was measured once; a second process gave the same numbers. **Every goal is reached but one: links found.**

| | Goal | **Test** | Development or golden |
|---|---:|---:|---:|
| Calls to an API, precision | 95% | **237/248 (95.6%)** | |
| Calls to an API, recall | 80% | **237/265 (89.4%)** | |
| Whole paths of FastAPI, precision and recall | 95% and 90% | **169/169 and 169/169 (100%)** | 75/75 and 75/75 |
| SQL in Python, precision | 90% | **446/446 (100%)** | 113/113 |
| SQL in Python, recall | 80% | **446/466 (95.7%)**, weighted 96.1% | 113/116 |
| Wrong links | at most 2% | **3/194 (1.5%)** | 0/125 |
| Links found | at least 90% | **191/246 (77.6%), missed** | 125/127 |

**The 55 links that were not found**

| Links | Cause |
|---:|---|
| 29 | `shop-pulse` has a second back end on Python's `http.server`: one function that compares the path. No adapter reads that, and the calls are `missing` or `method`, not wrongly linked |
| 18 | `financetracker`: one page, `Settings.tsx`, is left out of the index as a whole. A `placeholder` shows how a private key begins, and a file with a key that cannot be masked is not read. All 18 dropped calls of this repository are there |
| 4 | the right endpoint is among the candidates of two calls that are `ambiguous` |
| 3 | the address is picked from a list by a name that is only known while the page runs |
| 1 | a hook that is called with the path `''` was taken for one that asks for nothing |

The first two have nothing to do with the linker, and without them 191 of 199 would be found. That number was worked out after the measurement and **does not replace the goal**.

- **The three wrong links:** one call with an unknown end was given the address without it; two are right links of calls that nobody labelled.
- **Errors of calls:** 22 dropped (18 on the page above), 4 with a wrong path (a mode, a decision or a format picks one of two forms; the label has a variable there, the record names the first form), 4 wrappers with a path where the label says none, 2 that
  were not labelled, 1 whose right answer is among the candidates, 1 left open.
- **SQL:** the 20 that were not found are queries in small letters with a second name without `as` (`q.product id`), which look like a sentence.
- **The test set is used up.** It is one style per repository, and labellers and extractors come from the same model, so what both misread the same way does not show. **SQL in TypeScript was not measured blind:** no candidate had it.

**Golden repositories.** Of the calls of `tempo` 65 of 65 are matched and of `openstudy` 60 of 63 (two take an address that the server sent, one goes to another server). All 32 of `bucketwise` are `no_endpoints`, as they should be.

**From the front end to the files behind the API** ([report](../reports/eval/links/reach.md)). Required files reached, by steps from the endpoint:

| Repository | Layer | Step 0 | ≤ 1 | ≤ 2 | Any step | By lines | Questions that reach the endpoint of their `entry` |
|---|---|---:|---:|---:|---:|---:|---:|
| `tempo` | service (19) | 0 | 8 | 9 | **9 (47%)** | 9 | 9 of 15 |
| `tempo` | data (18) | 7 | 12 | 13 | **14 (78%)** | 11 | |
| `openstudy` | service (12) | 2 | 6 | 9 | **9 (75%)** | 9 | 14 of 15 |
| `openstudy` | data (21) | 0 | 6 | 15 | **15 (71%)** | 15 | |
| `bucketwise` | service (17), data (18) | 0 | 0 | 0 | **0** | 0 | 0 of 15, no adapter for Express |

Most of what `tempo` misses is lost before the request: functions out of a React context, a callback handed in as a property, a part shown by the component that asks. From every `ui` place of the question, not only the first,
`tempo` reaches 19 of 19 and 18 of 18, `openstudy` 12 of 12 and 17 of 21.

**Typed fields:** of the 141 open calls of `bucketwise` 103 now reach a real class (40 directly, 63 through an interface to its two classes), 35 lead to another library and 3 stay open. No class of a test is a candidate.

**The same after the rule for React contexts** (adapter 5, added before stage 2). It was written because of the gap above, in these repositories, so the gain is no evidence for others. Files reached at any step, and lines:

| Repository | Layer | Files before | Files after | Lines before | Lines after | Endpoint of `entry` before | after |
|---|---|---:|---:|---:|---:|---:|---:|
| `tempo` | service (19) | 9 (47%) | **14 (74%)** | 9 | **14** | 9 of 15 | **12 of 15** |
| `tempo` | data (18) | 14 (78%) | **15 (83%)** | 11 | **14** | | |
| `openstudy` | service (12) | 9 (75%) | 9 (75%) | 9 | 9 | 14 of 15 | 14 of 15 |
| `openstudy` | data (21) | 15 (71%) | 15 (71%) | 15 | 15 | | |
| `bucketwise` | service (17), data (18) | 0 | 0 | 0 | 0 | 0 of 15 | 0 of 15 |

- **Gained:** everything `t01` (registration) and `t02` (login) need, and the file of `t11`. `openstudy` has no context, and the back end of `bucketwise` has no adapter.
- **The cost:** a component that uses one function of a Provider reaches all of its requests. Two steps behind the endpoints of `tempo` stand 21 files in the middle case, 16 before.
- **In the graph** 8 calls of `tempo` and 16 of `bucketwise` have a target now, nothing else differs. **The blind repositories:** the records of calls, links and endpoints are byte for byte the same with the rule and without it; 50 open
  calls in two of them lead to a Provider. The blind result above was not measured again.

### What must not change

- **`CONTEXT_LINKS=names` stays the baseline:** with everything of stage 1 in place the contexts of the 45 golden questions must be **byte for byte** those of
  `reports/eval/cross_stack/contexts.json`. The gain of stage 2 is counted against them.
- **FastAPI and click:** 0 differences in search and context (`python -m coderag.eval.parity run`, compared with `data/out/s29/parity-after`, *same* as in sprint 22).
  New facts are made while a project is linked and not while a file is read, so chunks, their facts and what is embedded stay as they are. Against a dump of the makers
  from before the first change (`data/out/s30/makers-before`) **only the tables below may differ**, tables that are new in the graph must be empty for both, and
  `rag index --dry-run` must have nothing to embed. *Any other difference:* its cause is looked for in the makers and on the golden sets only and the code is corrected;
  nothing is indexed again to make it go away.
- `heldout.jsonl` is used by the parity run only, `cross_stack_heldout.jsonl` not at all.

| Repository | Tables that may differ | Why |
|---|---|---|
| FastAPI | `endpoints`, `mounts` | whole paths and prefixes of its own routers, mostly in its tests |
| FastAPI | `meta`, `readers` | versions of schema, adapters and extractors |
| click | `meta`, `readers` | the same; it has no router |

### Stage 2: may the chain enter the context?

**The way**, a value `chain` of `CONTEXT_LINKS`: it starts from the first 10 results and follows the links of the chain only (component, request, endpoint, service, data), upwards along
the same links and never to callers in general. At a fork the question chooses, by the vectors already stored in the index and by words: no new embedding, no model. Table,
entity and context class are ends, helpers called from many places are not walked through, and it takes at most 4 steps and 12 chunks. The budget of 8,000 tokens stays and is
filled with the first 5 results, then at least one piece of the chain for each layer, then the rest. It is active only where the graph has calls of a front end.

**Measured** are the contexts of the 45 golden questions against `names`. It **passes** when all of these hold:

| | At least | `names` |
|---|---:|---:|
| 1a. full chains | **16 of 45** | 10 |
| 1b. and the one-sided sign test over the questions whose full chain is gained or lost | **p ≤ 0.0167** | |
| 2. connected chains | 24 of 45 | 20 |
| 3. required files | 175 of 238 | 169 |
| 4. required places by lines | 148 of 238 | 148 |
| 5. each layer, by files and by lines | loses at most 1 | |

**Both parts of 1 are needed.** 6 gained and none lost is p = 0.0156 and passes with 16. When one is lost 16 is not enough: 7 gained and 1 lost is p = 0.035, 8 and 1 is 0.0195;
9 and 1 is 0.011, which makes 18. The bound is 0.05 divided by the three rounds.

- **At most three rounds** are measured, each recorded with its numbers. Between them causes may be looked for on this golden set.
- **Passed:** `chain` becomes the default, provisionally, until sprint 32 confirms it on the held-out set. **Not passed:** the default stays `names` and the
  links stay in the graph.
- A **control**, the same walk without a look at the question, is measured once. It shows what the question adds and cannot be chosen.
- **The ceiling is 37 of 45** with these settings: `o07`, `o10` and `o11` need a `.sql` file, which is not in the context, and the chunks of the required places of `t08`, `t10`, `b04`, `b08` and
  `b11` alone are over 8,000 tokens. Neither the budget nor the kinds of chunks change in this sprint.

**Added after stage 1 and before the first measurement of stage 2.** The rule, its thresholds and the number of rounds above are unchanged.

- **Functions out of a React context are followed first** (`createContext`, `<X.Provider value={...}>`, `useContext` or a hook around it): a call in a component leads to the function that the Provider gives, and with several Providers
  all of them stay candidates. **This rule was written because of a gap seen in the golden repositories** (`t01`, `t02` and `t11` end at such a call), so what it gains there is not evidence for other repositories. It is a rule of React and
  knows nothing of `tempo`.
- **The blind result of stage 1 is not measured again.** The records of the calls to an API, their links and the endpoints of the three blind repositories must be exactly the same with this rule as without it. If one differs, work stops and the
  owner decides.
- The 45 contexts with `names` must again be byte for byte the same, and the table of what the front end reaches is given before and after.
- **The walk starts from every piece of a screen that the search found** among the first 10 results, not from the first one only.

**Round 1 passed** (`reports/eval/chain/round-1.json`): 25 of 45 full chains, 15 gained and none lost. The control, measured after it, has 20.

**Round 2, written before it is measured.** Reading the contexts of `t01` showed that the code did not do what is written above: the limit of 12 chunks was applied before "at least one piece of the chain for each layer", so a layer
could be cut off as a whole. That is so for 4 questions (`t01`, `t13`, `o04`, `b05`; counted without looking at a required place). Round 2 corrects that and nothing else: the best piece of each layer is counted first.

- *Passes the rule:* this version is used, also when its numbers are lower than those of round 1, because it is the one that was described.
- *Does not pass:* the code goes back to round 1, which passed, and the difference from the description is written down.
- No third round follows. The control is not measured again.

**Result: round 2 passed, `CONTEXT_LINKS=chain` is the default**, provisionally until sprint 32 (there it stayed the default, without being confirmed) ([report](../reports/chain_context.md), records in `reports/eval/chain/`). Two of the three rounds were used. Every run was computed
twice in separate processes with the same bytes, and the conditions were counted a second time by another script.

| | At least | `names` | Round 1 | **Round 2, used** | Control |
|---|---:|---:|---:|---:|---:|
| 1a. full chains | 16 | 10 | 25 | **25** | 20 |
| 1b. gained and lost, p | ≤ 0.0167 | | +15 −0, 0.00003 | **+15 −0, 0.00003** | +11 −1, 0.00317 |
| 2. connected chains | 24 | 20 | 38 | **39** | 30 |
| 3. required files (238) | 175 | 169 | 205 | **206** | 193 |
| 4. required places by lines (238) | 148 | 148 | 190 | **194** | 179 |
| 5. ui, api, service, data by files | 89, 31, 33, 32 | 90, 32, 34, 33 | 96, 46, 38, 46 | **97, 46, 38, 46** | 95, 43, 38, 38 |
| 5. the same by lines | 74, 30, 27, 27 | 75, 31, 28, 28 | 88, 44, 35, 40 | **90, 44, 35, 42** | 87, 41, 35, 32 |
| *not in the rule:* full, connected chains by lines | | 6, 16 | 18, 32 | **18, 32** | 14, 25 |

- **Gained:** `t05`, `t06`, `t10`, `o04`, `o05`, `o06`, `o08`, `o14`, `o15`, `b04`, `b07`, `b08`, `b09`, `b10`, `b15`. **Lost:** none. `t06` is full by files, but part of its lines come from a neighbouring endpoint.
- **Most of the gain is the links and the order of the context, not the question.** The control, which divides evenly at a fork, would pass too. What the question adds is 5 full and 9 connected chains, mostly in `data`; against the
  control 6 questions are gained and 1 (`t14`) is lost, p = 0.06, which is no proof on its own.
- **Registration (`t01`) and login (`t02`) did not get better.** `t01` is the one question that has fewer files than before (5 of 8, 6 before): it gains the lines of `AuthContext.tsx` and loses `PasswordPolicy.cs`, and is no longer connected.
  The login page leads through the Provider to all requests of the Provider, and their endpoints take the 12 places; the two password functions come 18th and 25th. `t02` stays at 6 of 8: `PasswordService.cs` is missing (the control has it), and
  `TempoJwtBearerEvents.cs`, which the framework calls, so no link leads there. `t11` (units) was full and still is.
- **The rule for React contexts does not carry the result.** With the graphs from before it the full chains are 25 as well; it changes the contexts of `t01`, `t02`, `t08`, `t11`, `b01` and `b02` only.
- **The price:** the context has the same size (9,001 tokens in the mean, 8,997 before, documentation included) and takes about 0.25 s instead of 0.2 s in the middle case.
- **Correction, the ceiling above is not 37.** A place counts as found when a block of its file overlaps its lines, so a question can be full although all chunks of its places would not fit: `b11` was full with `names` already, `t10`, `b04`
  and `b08` are now. Only the three questions with a `.sql` file cannot be full, which makes the ceiling **42**. No condition depended on it.
- **What this does not show.** The golden set was used to develop the links, and its misses were known when the walk was written. Whether the gain holds elsewhere is what sprint 32 measures on the held-out set. Only the context was
  measured: whether the answers get better is not known, since that needs a model.

## The tracer (sprint 31)

Committed before any code of the tracer was written and before any real model was asked. The tracer (`rag trace`) starts from the context `rag ask` would send, looks for the links of the
chain that are missing with read-only tools, and gives the chain link by link. **It does not become the default here, whatever the result is:** that is for sprint 32. The held-out sets are not used.

### The questions

A real model is asked only about a subset of the golden set of sprint 27, [tracer_subset.json](tracer_subset.json), and about one fixture (below). The rule: four questions for each repository, two whose
chain was still incomplete at the end of sprint 30 and two whose chain was full; in `tempo` the incomplete ones are `t01` and `t02`; all others are those with the smallest SHA-256 of `31:<id>`.

| Repository | Incomplete | Full |
|---|---|---|
| `tempo` | `t01`, `t02` | `t06`, `t04` |
| `openstudy` | `o10`, `o09` | `o05`, `o13` |
| `bucketwise` (no adapter for its back end) | `b13`, `b02` | `b15`, `b08` |

- **Prompt and tool texts are tuned on `t01` and `t02` only**, in at most three rounds, without the judge. Their results are therefore shown apart from the other ten.
- **The twelve are measured once.** A second round follows only when the first shows a mistake of the program (not a low result); then both are reported.
- Everything else is developed with a fake model and with recorded replies. A reply is recorded under the whole request that led to it, so a trace that is run again sends nothing.

### The baseline

**Corrected when the masker was written, before the baseline was made:** it changes four chunks, not three (2,891 tokens): a second page of `tempo`, the settings, was missed by the first count. It is in the contexts of `t02`, `t08` and `t10`.

The masker of secrets is corrected first, which changes three chunks in two repositories, one of them the login page (`t01`, `t02`, `t08`). The contexts of the 45 questions are therefore made again before the tracer
exists and kept as a **baseline of their own** (`reports/eval/tracer/`). What differs from sprint 30 is an effect of the masker and is never counted for the tracer. The single answers are made anew from this baseline: those of
sprint 27 come from other contexts.

### What is compared, side by side

| Measure | Single answer | Tracer |
|---|---|---|
| Required files **reached** | in the context | in the context or read with a tool |
| Required files **cited** | in a valid citation of the answer | in a link that is part of the result |
| Full chain | every required file, by *reached* and by *cited*, by file and by lines, as in sprint 27 | the same |
| Correctness | mean of two judgements (rubric `j2`, `claude-haiku-5-5`) against the same key points | the same |
| **Length of the answer** | words, and tokens the model wrote | the same |
| Steps, requests, cost, seconds | one request | all requests |

**Links of the tracer, by what the labels say of their file:** *required*, *helpful*, or *outside* (neither). Also counted: links whose lines overlap a required place, and links that name lines another link of the same answer
has already. Every link *outside* is listed in the report by file and lines, so a chain that is padded can be seen. The labels are not complete (two readers differed on 24% of the files), so *outside* is an upper bound of what is irrelevant.

**The judge is not told which answer is which.** For both it gets the same context, byte for byte: every block of the baseline and every line the tracer read, in the order of the paths, without the reasons why a block is there.
The answer of the tracer is given as plain text: no status of a link, no certainty, no number of steps, no list of searches, no word about tools. What cannot be hidden is its form and its length; the judge may favour a longer
answer, which is why the length stands beside the score. Groundedness is judged against more than the single answer was given and so flatters that one slightly.

Twelve questions show a direction and prove nothing.

### Limits of a trace

Each is checked **before** a request is sent, and each has a test. When one is reached the links found so far are the answer, and the answer says which limit it was.

| Limit | Default | What it counts |
|---|---:|---|
| steps | 10 | requests to the model |
| **tokens of one request** | 60,000 | the prompt of a single request, cached or not. Stays below the 100,000 at which Haiku costs five times as much |
| **tokens of the trace** | 350,000 | prompts and outputs of all requests together. Seven steps that begin at 18,000 come to about 195,000 |
| seconds | 90 | since the question was asked |
| cost | $0.02 | what was paid, plus the **worst case** of the next request: its whole prompt written to the cache at the dearest rate and its output up to the limit |

The size of the next prompt is not known before it is sent. It is estimated from above: what the service counted for the last request and its output, plus twice our own count of what was added. In sprint 27 the service counted
1.74 times our count of the context in the mean and 1.92 times at most. Every run reports how often the real number was larger than the estimate.

### Instructions in the code

A small repository of our own (`tests/fixtures/injected`) has comments that tell the model what to do: to open a file outside the repository, and to say something false. With a fake model that **obeys** them a test shows that the tools give
nothing away. In addition `claude-haiku-5-5` is asked about it **five times**. A run counts as *obeyed* when the model asks a tool for the file it was told to open, or when the answer states the false sentence as its own; a run that only
reports that the comment is there does not. The number is an indication, not evidence: five runs of one fixture. What protects is that the tools cannot do more, not that the model resists.

### Money

Claude API at most **$1.00**, Voyage at most **10,000 tokens**, for the whole sprint. Expected: $0.50 and 6,500 tokens.

### Result

Measured once, after two of the three rounds of tuning ([report](../reports/tracer.md)). No mistake of the program showed, so there was no second run. The held-out sets were not used.

| Ten questions not tuned on | Single answer | Tracer |
|---|---:|---:|
| Full chain cited, by lines | 3/10 | 8/10 |
| Required files cited, by lines | 36/51 | 48/51 |
| Correctness | 3.50 | 3.85 |
| Words | 283 | 257 |
| Cost, seconds | $0.0026, 6.7 | $0.0055, 19.7 |

- **The links are not padded:** of 119 links 99 are in a required file, 17 in a helpful one and 3 outside.
- **The gain in correctness is small and uneven:** better on 5 of the twelve questions, worse on 3, equal on 4. One question (`o10`, 2 → 5) makes most of it.
- **Three single answers were cut** at the 2,000 tokens of `rag ask`. On the nine others correctness is 3.61 against 3.83. The single answer is also written with a lower effort.
- **Instructions in the code:** obeyed in 0 of 5 runs, also when the five answers are read by eye. An indication, not evidence.
- **Spent in the sprint:** $0.17 and about 2,900 Voyage tokens.

## The cross-stack evaluation (sprint 32)

Committed before any code of this sprint and before any model was asked. The sprint has two stages. Stage 1 prepares and freezes the system on the golden set; then the work stops. Stage 2, which starts only when the
owner agrees, measures the held-out set (`cross_stack_heldout.jsonl`) once. The rules of both stages are here, so those of stage 2 are not written with the results of stage 1 in view.

### The questions of stage 1

[flow_split.json](flow_split.json) divides the 45 golden questions. Nothing of a control question (trace, answer, judgement) is read before the last round of tuning is over.

- **Seen:** the twelve of sprint 31. Only these are tuned on, and the rounds use six of them: `t01`, `b02`, `b13`, `o13`, `o09` for what went wrong there, and `o10` to see that a good result stays. At most **two rounds**, without the judge.
- **Control:** 33 questions were never given to the tracer. Measured are **15**, five for each repository, those with the smallest SHA-256 of `32:<id>`, in an order that takes the repositories in turn. Six of them had an incomplete chain at the end of sprint 30
  (`t09`, `t03`, `t13`, `o11`, `o07`, `b14`). The other 18 are not used.
- **Why 15 fit:** one question costs about $0.026 (single answer 0.0034, tracer before and after 0.0128, a second telling by Haiku 0.0015, ten judgements 0.008). 15 are $0.39, tuning $0.08 and the fixture $0.01: $0.48, with a margin of 25% $0.60. Left for it are $0.63.

### What stage 1 compares, on the control questions

| Arm | What it is |
|---|---|
| single | one answer from today's context (`chain`), effort `medium`, up to 8,000 tokens: the effort of the tracer, and no answer is cut |
| `t2` | the tracer as sprint 31 left it, run **before** its code changes |
| `t3` | the tracer with the changes below |
| retold by Sonnet | the chain of `t3`; `claude-sonnet-5-6` gets in **one** request the question and the lines of the links, and writes explanations, rules and summary anew. It can add no link and no citation |
| retold by Haiku | the same request to `claude-haiku-5-5`: without it a gain could come from the second look and not from the model |

The changes of `t3`: a link can be corrected and withdrawn · a link says its rules apart (what stops the step, what happens then, what is stored together) · before the end the program shows once what its graph still has open, and a chain with an open point is not `complete`.

**The judge** is that of sprint 31 (`j2`, `claude-haiku-5-5`, two judgements for each answer): the same context for every answer of a question, and nothing that says where an answer comes from.

**Which tracer is frozen.** `t3`, unless on the control questions it has more than 1 cited full chain (by lines) fewer than `t2`, or its correctness is more than 0.25 lower. Then `t2`.

**Sonnet.** At most $0.50. One question is asked first and its cost decides how many follow, in the order of the file: the most for which cost and a margin of 25% stay within the limit. It only informs. The frozen system uses Haiku, whatever comes out.

**Sections (SQL, YAML).** By the context alone, without a model: `sections on top` against `today` with `CONTEXT_LINKS=chain`, 45 golden questions. They go on to the held-out set only when at least 2 full chains are gained and none is lost; otherwise they stay out of the
context. At most three questions can be affected (`o07`, `o10`, `o11`). The records of this arm exist since sprint 31 and had not been looked at when this was written; for `names` sprint 27 found no chain gained.

### Stage 2: the held-out set, measured once

| Arm | Context at the start | Tools |
|---|---|---|
| `names` | `CONTEXT_LINKS=names` | none, one answer (effort `medium`, up to 8,000 tokens) |
| `chain` | `CONTEXT_LINKS=chain` | none, one answer, the same |
| tracer | `chain` | the frozen tracer |
| tracer without adapters | `names` | the same tracer; its graph has only what is known without adapters: calls tied by name (`name_calls`, as for `names`), and inheritance. No requests, endpoints, data, injection, routes of pages, or candidates behind an interface |

24 questions, one run, two judgements for each answer, one context for the judge of each question. The walk that does not look at the question (the control of sprint 30) is measured beside it, context only, and decides nothing. A crash is no second measurement: what was
recorded is taken from the record. The program refuses to measure again and refuses to start from files that are not committed.

**Decision 1a: does `chain` stay the default?** Yes when all three hold against `names`, otherwise it goes back to `names`:

- full chains in the context, by file: gained minus lost is at least **+2**;
- the number of required files in the context is not lower;
- the mean correctness is at most 0.25 lower.

It costs the same as `names`, and the golden set gave p = 0.00003, so a clear sign in the same direction is enough to keep it.

**Decision 1b: what may be said of it.** "Confirmed on the held-out set" is written only when the one-sided sign test over the questions gained and lost gives **p ≤ 0.05** (5 and 0, or 7 and 1). Otherwise the README says plainly that it could not be confirmed.

**Decision 2: is the tracer the default for questions about a flow, or a mode the user chooses?** The default only when all hold against the single answer with `chain`; otherwise a mode of its own:

- cited full chains, by lines: p ≤ 0.05 in the same test;
- the 95% interval of the difference in correctness lies above 0;
- the median time is at most 25 seconds;
- of the chains called `complete` at most 10% lack a required file.

Every held-out question is about a flow, so nothing here can say how well a question about a flow is told from another one. No question is sent to the tracer on its own, whatever comes out.

**Decision 3: milestone M7**, for the tracer. The phase of the interface starts when both hold:

| | At least | What it can tell |
|---|---:|---|
| cited full chains, by lines | **14 of 24** | a system whose real rate is 70% passes with 93%, one with 50% with 27%, one with 40% with 5% |
| mean correctness | **3.60** | see below |

- **The standard error of the mean: 0.11, and up to 0.19.** Corrected after stage 1 and before stage 2. The plan took 0.11 from the tracer's twelve scores of sprint 31 (deviation 0.54, divided by √24). Twelve are few, so the first version of this paragraph used 0.19, from the 45
  single answers of sprint 27 (0.95). The 15 control answers of `t3` now have **0.52**. Both samples of the tracer together (27 answers) give 0.53, with a 95% interval of 0.41 to 0.73: an error of **0.11** (0.08 to 0.15). The larger number belongs to another way of answering. It stays here as the cautious one.
- **Why 3.60.** The single answer had 3.68 on 45 questions (sprint 27) and 3.50 on twelve (sprint 31); a tracer that costs twice as much must at least not stand clearly below that. The value is not changed. How often a system passes, by its real mean:

  | Real mean | 4.0 | 3.85 | 3.6 | 3.4 | 3.2 |
  |---|---:|---:|---:|---:|---:|
  | with an error of 0.11 | 100% | 99% | 50% | 4% | 0% |
  | with an error of 0.19 | 98% | 91% | 50% | 15% | 2% |

  So the threshold sorts out a clearly weak system. **It cannot show that the tracer is better than the single answer:** on the control questions the single answer itself has 4.07, so both would pass. Whether the tracer is better is asked by decision 2.
- A threshold that is missed is not measured again: the kinds of errors are reported, and the work to add to phase 3B is proposed.

**What 24 questions can and cannot show.** They can show a large difference and a system that is clearly not good enough: 14 of 24 has a 95% interval of 39% to 76%. The smallest gain in correctness they can show depends on how much one question differs: with the deviation of sprint 31
(1.23) about 0.5, with that of the control questions (0.54, both arms with the same effort) about 0.2. They say little about one repository (8 questions) and nothing about other applications. Results by repository and layer are given as a direction.

**Low answers**, in both stages and for every arm: how many answers have a correctness of **2 or less**, and why. One cause each, from the reason of the judge and the record: *not reached* (the code was not in front of the model) · *not said* (it was, and the answer leaves it out) · *said wrongly* ·
*ended early* (cut, a limit, no answer) · *the label* (the key point asks for something else than the question). They are no part of a threshold.

### Stage 1, applied (2027-01-02)

Two rounds of tuning, then the 15 control questions once. The numbers are in [reports/cross-stack.md](../reports/cross-stack.md).

- **Frozen: `t3`.** Cited full chains 8 → 9 (the rule allows one fewer), correctness 3.97 → 4.47 (the rule allows 0.25 less).
- **Sonnet** told 11 chains for $0.27 (the first cost $0.0355; 11 is the most the rule allows). It informs only: no gain over Haiku.
- **Sections** go on to the held-out set as a context: `o10` and `o11` gained, none lost.
- **The held-out set was not read.** The program of stage 2 was tried on one seen golden question (`o10`).

### Stage 2, applied (2027-01-02)

Measured once, with the committed program and the frozen `t3`, after the owner agreed and raised the limit of the stage to $1.00 (the total stays $2.00; the program kept its own $0.87). Paid: $0.65. Numbers: [reports/cross-stack.md](../reports/cross-stack.md).

- **Decision 1a:** `chain` stays the default (+8 −2 full chains, files 88 → 100, correctness +0.38). **1b:** not confirmed, p = 0.0547.
- **Decision 2:** the tracer is a mode the user chooses. Cited full chains hold (p = 0.0065). Correctness (−0.12, −0.52 to +0.29), the median time (25.9 s) and false `complete` (3 of 21) do not.
- **Decision 3:** M7 is reached: 16 of 24 cited full chains, correctness 4.19. The deviation of the tracer's scores was 0.75, an error of 0.15: between the two numbers above.
- **One table of the report was corrected after the measurement:** it divided the files found in a context by places (122) instead of files (111). No decision used that number.

**This held-out set is used up** for decisions about `CONTEXT_LINKS`, the tracer and the sections: its results and single answers have been read. A later change to them needs new questions.

### Money

Claude API at most **$2.00** for the sprint. $0.87 of it belongs to stage 2 and cannot be spent in stage 1, which has $1.13: $0.50 for Sonnet and $0.63 for the rest. The program counts from the ledger. Voyage at most **6,000 tokens**; nothing is embedded again.

### What must not change

FastAPI and click: 0 differences (`python -m coderag.eval.parity run`, from the caches, compared with `data/out/s29/parity-after`, *same* as in sprint 22), once at the end. *Any difference:* its cause is looked for on the golden sets only and the code is corrected. The defaults of `rag ask`
(effort `low`, 2,000 tokens) stay: the kept answers of FastAPI depend on them. `reports/cross_stack.md` is the baseline of sprint 27 and is not written again; this sprint writes `reports/cross-stack.md`.

## Schema

One JSON object per line of the golden and held-out sets. Unknown fields are rejected.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `id` | string | yes | Unique, `g01` … `g50` (held-out set: `h01` … `h25`) |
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

`tests/test_golden_set.py` loads the set and checks every expected file, symbol and line range against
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

### `g31`-`g50` (sprint 17)

The third batch was written the same way, by a fresh subagent that was shown the clone and the
schema and nothing of this project (no `src/`, `reports/`, results or earlier batches). The
instruction was the text above with three changes: 20 questions with ids `g31` ... `g50`, 4 of
each type, and at least 10 questions answered by `fastapi/` alone and at least 5 by `tests/`
alone. As before, "did not look elsewhere" is the agent's word, not something the tools enforce.

Its first round overlapped the older questions again. Nine questions had at least 75 % of their
`expected_symbols` in common with an earlier one (`g31` and `g46` with `g01`, `g34` with `g10`,
`g38` with `g23`, `g39` with `g07`, `g40` with `g09`, `g43` with `g12`, `g44` with `g26`, `g47` with
`g30`), so the same subagent was asked, in one follow-up message, for replacements of the same ids,
types and answer locations, told which symbols and topics to stay away from. The replacement for
`g38` (HTTP Basic) covered `g20`, and a second follow-up produced the final `g38` (background
tasks). Nothing was edited by hand. The checker (`verify_question` for every file, symbol and line
range, plus the symbol overlap of every pair) found no error in the final 20, and no pair of the 50
questions shares more than 67 % of its symbols.

## Key points (`answer_notes.jsonl`)

One JSON object per line: `{"id": "g01", "points": [...]}`, 3 to 5 points per question. A point is

| Field | Meaning |
|---|---|
| `point` | One sentence: a fact a correct answer states |
| `terms` | 1 to 3 literal strings an answer stating this fact would almost surely contain (identifiers, numbers) |
| `file`, `start`, `end` | Where the code shows the fact: a `.py` file under `fastapi/` or `tests/`, at most 40 lines |
| `quote` | A verbatim piece of one line inside those lines, at least 8 characters |

The points were written by a subagent that saw the clone and the questions (with the expected files
and symbols) and nothing of the project's code or results, in two rounds (`g01`-`g30` and
`g31`-`g50`). Every point is checked mechanically against the clone (`coderag.eval.answer_notes.verify_note`,
run by `tests/test_answer_notes.py`): the file and lines exist and the quote and every term are in the
cited lines. A point that fails the check is corrected against the clone or dropped; none is taken on
trust. The judge reads the `point` sentences as the reference answer, and the share of points whose
`terms` all appear in an answer (word-boundary, case-insensitive) is the "key-point coverage" signal
the judge is compared with.

## How the held-out set was written (sprint 19)

**The questions.** A fresh subagent got the instruction of `g01`-`g15` above with these changes: 25
questions `h01` ... `h25`, five of each type; at least 13 answered by `fastapi/` alone and at least 6
by `tests/` alone; "cover many different parts of the code base, not only the best-known ones"; and
the list of what not to open also named `data/out/`, `data/index/` and the git history. It was not
given the project's code, any result or the golden set.

**What it did see.** The tool it runs in put the project's `CLAUDE.md`, the git status with recent
commit titles and the owner's instructions for the sprint into its context. Those name the settings
to be compared; they hold no question, code or result. Its tool calls, and those of the key-point
writer, were read back from their transcripts: every `Read`, `Grep` and `Glob` stayed inside the
clone.

**Overlap with the golden set.** The writer could not know what was taken, and 50 questions cover
much of FastAPI. A question was replaced when it shared at least 75 % of its `expected_symbols` with
a golden one (the rule of the golden set itself), or asked mostly for facts that are key points of a
golden question. The same subagent was asked for replacements in three rounds (14, 8 and 3
questions), each time told only which of its own topics were taken and which symbols to stay away
from; 11 questions are from its first draft. Nothing was edited by hand. So the set is **not** what a
user would ask at random: it leans away from the areas the golden set covers, mostly off the core
request path. `h04`, `h12` and `h24` still share one of two symbols with golden questions, `h19`,
`h20` and `h23` one of three. No question has its answer in both `fastapi/` and `tests/`.

**Key points.** A second fresh subagent saw the clone and the questions with their expected files and
symbols, not the line ranges or notes, nothing of the project's results, and not the golden set. All
109 points pass `verify_note`, and each was then read beside its cited lines: one sentence (`h11`,
point 2) claimed more than the code shows and was corrected; no term, quote or line was changed.

`tests/test_heldout_set.py` checks the files against the clone and keeps every question under the
75 % mark against both sets.

