# The cross-stack evaluation (sprint 32)

Written by `python -m coderag.eval.flow_run report` from the records in `reports/eval/flow/`. What is compared and by which rule was committed before the measurement ([eval/README.md](../eval/README.md), "The cross-stack evaluation (sprint 32)").

## The result

The held-out questions were asked once, on 2027-01-02, by the system that stage 1 had frozen (`t3`, Claude Haiku 5.5), for $0.65. Nothing was changed between the freeze and the measurement, and nothing was measured again.

| Decision | Outcome |
|---|---|
| 1. `chain` as the default context | **stays**: 8 full chains gained, 2 lost. **Not confirmed**: p = 0.0547, the rule asks for 0.05 or less |
| 2. The tracer | **a mode the user chooses**: it finds far more of the chain, but its answers are not more correct and it misses the limits for time and for false `complete` |
| 3. Milestone M7 | **reached**: 16 of 24 cited full chains (14 needed), correctness 4.19 (3.60 needed) |

## What stage 2 says

- **The tracer finds the chain; the answer is not better for it.** Full chains cited by lines: 16 of 24 against 6 with the single answer (12 gained, 2 lost, p = 0.0065). Correctness: 4.19 against 4.31, a difference of −0.12 (−0.52 to +0.29). On the control questions of stage 1 it had been +0.40. That gain did not repeat.
- **What the tracer leaves out.** On the ten questions where it scores lower, the chain is complete in seven. The reasons of the judge name things left unsaid at the end of the flow (`th08`: the key field is cleared; `bh01`: the list is loaded again), formulas and values (`th05`: 220 minus the age), and what a request does *not* send (`bh03`).
- **`chain` also makes the answer better** than `names`: +0.38 (+0.10 to +0.67). That was not the rule for "confirmed", so the word is not used.
- **How much the question itself helps is open.** The walk that does not look at the question reaches 15 full chains, `chain` 16.
- **The adapters are not shown to help the tracer.** Without them it cites 14 full chains instead of 16 and its correctness is 0.15 lower (−0.06 to +0.33). Searching and reading make up for most of the missing links. The gain is in Bucketwise Planner alone (6 against 3 of 8); in OpenStudy it is one chain fewer.
- **Sections (SQL, YAML) on top** complete two more contexts (`oh02`, `oh06`) for 1,100 tokens and lose none, as on the golden set. They inform only, and stay out of the context for now.
- **Few questions.** One chain more without a loss would have given `chain` its p. 16 of 24 has a 95% interval of about 47% to 82%.

### Why the tracer is a little less grounded

4.31 against 4.48 for the single answer, a difference of −0.17 (−0.40 to +0.06). Every judgement under 5 of both arms was read, and every sentence that the judge named was looked up in the code ([eval/flow_readings.json](../eval/flow_readings.json)). The classes were fixed before the measurement.

| What the judgement under 5 rests on | Tracer (of 48) | Single, `chain` (of 48) |
|---|---:|---:|
| The judge was not shown code that the tracer had read | 0 | 0 |
| The judge names a sentence, but the code it was shown supports it | 10 | 10 |
| The judge names no unsupported sentence | 15 | 11 |
| **A sentence that the shown code does not support** | **7** | **3** |

- **It is not missing code.** All 25,109 lines that the tracer read or cited were in the context of the judge.
- **Seven judgements are about real unsupported sentences,** in five answers. Three of these sentences are true or a fair inference, but nothing shown says so (`th01`, `th07`, `oh01`). Two are misleading: `th08` says that the button trims the key (the server does), `oh08` that a folder is moved as one directory (the route moves file by file). No invented code was found. Of the three of the single answer two are false: it says that code was not in its context when it was.
- **The rest is the judge's habit** of giving 4 for "nothing clearly invented". The tracer writes half as much again (433 words against 292), which gives more to doubt. Among its own answers, though, the longer ones are not scored lower. So the difference is small, may be chance, and is only partly real.

### Why links are missing

The tracer left 11 required places in 8 questions without a citation by lines. One cause each, in the order fixed beforehand:

| Cause | Places | Where |
|---|---:|---|
| A limit ended the trace | 4 | `th05`, all four: the next request could have passed the cost limit of $0.02 |
| The link exists, or the code was shown, but it was not recorded | 4 | `oh01` (took the twin of the code on another page), `oh05`, `bh03`, `bh05` |
| The label is arguable | 2 | `th02`, `th07`: other lines of the same function or service are cited |
| No edge leads there | 1 | `oh02`: the foreign keys in force are in a later migration; the graph has no edges into SQL files |

So the links of the graph are hardly the limit any more: one place of eleven. The model passing over what it saw, and the cost limit, are.

## What stage 1 says

Fifteen golden questions that the tracer had never been given, asked once. They show a direction. The held-out set was not read, and nothing here decides a default.

- **The changes to the tracer helped.** `t3` is more correct than `t2` (+0.50, better on 12 of 15 questions) and cites nearly the same number of full chains (9 against 8). Where it gained, the judge mostly missed a rule in the answer of `t2` that `t3` states: the 1 m and 1 s of the duplicate check (`t03`), and the user in the condition of an update (`o06`).
- **It is better than the single answer, also in a fair comparison.** Both had the same effort and no answer was cut. Correctness is 4.47 against 4.07, full chains cited by lines 9 against 4, none lost.
- **It costs more.** $0.0081 against $0.0028 for a question and a median of 29 seconds against 9. `t2` needed 22 seconds. Decision 2 of stage 2 asks for at most 25 seconds, so as it stands `t3` will probably miss that condition.
- **It still says `complete` too often.** Three of its ten complete chains lack a required file (`t2`: five of fourteen). Decision 2 allows 10%.
- **Groundedness is a little lower** (4.20 against 4.57 for `t2`, 4.53 for the single answer). For `t3` the reasons of the judge were read: they name small overreach and loose line ranges, and no invented code. In `b11` the tracer says that it did not find a route. That is true of what it was shown, but the line stands further down in a file that it had opened in part. The answers are also longer (445 words against 270), so they hold more statements that can be a little off.
- **Another model does not tell the chain better.** Sonnet got the same chains and the same lines. On the 11 questions that both told it is level with Haiku (−0.05, interval −0.27 to +0.23) at about four times the cost of a question. A second telling by Haiku changes nothing either (−0.03). With `t3` the telling is no longer the bottleneck.
- **No answer of any arm has a correctness of 2 or less,** so there is nothing to classify in stage 1.

The same judge model wrote the answers, and it may favour longer ones. The single answer with 310 words scores higher than `t2` with 270, and the second telling by Haiku is the longest (574) without scoring higher.

## Stage 2: the 24 held-out questions, measured once

### Decision 1: `chain`

| Measure | Found | Needed | Holds |
|---|---:|---:|---:|
| Full chains in the context, by file | 8 gained, 2 lost | +2 or more | yes |
| Required files in the context | 88 → 100 | not fewer | yes |
| Mean correctness | +0.38 | −0.25 or better | yes |
| Sign test, one-sided | p = 0.0547 | 0.05 or less | **no** |

`chain` stays the default. It could **not** be confirmed on the held-out set.

### Decision 2: the tracer

| Measure | Found | Needed | Holds |
|---|---:|---:|---:|
| Cited full chains, by lines | 12 gained, 2 lost, p = 0.0065 | p of 0.05 or less | yes |
| Difference in correctness | -0.12 (-0.52 to +0.29) | the interval above 0 | **no** |
| Median time | 25.9 s | 25 s or less | **no** |
| Called `complete` without a required file | 3 of 21 | 10% or fewer | **no** |

The tracer is a mode the user chooses.

### Decision 3: milestone M7

| Measure | Found | Needed | Holds |
|---|---:|---:|---:|
| Cited full chains, by lines | 16 of 24 | 14 of 24 | yes |
| Mean correctness | 4.19 | 3.60 | yes |

M7 is reached.

### The arms

| Measure | Single, `names` | Single, `chain` | Tracer | Tracer without adapters |
|---|---:|---:|---:|---:|
| Required files reached, by file | 88/111 | 100/111 | 108/111 | 107/111 |
| Full chain reached, by file | 10/24 | 16/24 | 22/24 | 20/24 |
| Required files reached, by lines | 77/111 | 91/111 | 107/111 | 105/111 |
| Full chain reached, by lines | 4/24 | 8/24 | 20/24 | 18/24 |
| Required files cited, by file | 80/111 | 92/111 | 105/111 | 103/111 |
| Full chain cited, by file | 6/24 | 10/24 | 19/24 | 17/24 |
| Required files cited, by lines | 70/111 | 86/111 | 102/111 | 100/111 |
| Full chain cited, by lines | 3/24 | 6/24 | 16/24 | 14/24 |
| Correctness (1–5) | 3.94 | 4.31 | 4.19 | 4.04 |
| Groundedness (1–5) | 4.42 | 4.48 | 4.31 | 4.31 |
| Citations (1–5) | 4.15 | 4.23 | 4.08 | 4.23 |
| Answers with a correctness of 2 or less | 1/24 | 0/24 | 0/24 | 0/24 |
| Words of the answer | 280 | 292 | 433 | 405 |
| Requests to the model | 1.0 | 1.0 | 5.8 | 6.3 |
| Cost of a question, $ | 0.0027 | 0.0028 | 0.0072 | 0.0075 |
| Seconds, mean | 7.7 | 7.9 | 26.4 | 27.1 |
| Seconds, median | 7.7 | 7.3 | 25.9 | 26.2 |
| Cut or ended early | 0 | 0 | 1 | 0 |

### Pair by pair

- **Single, `names` → Single, `chain`**: correctness +0.38 (95% interval +0.10 to +0.67; better on 12, worse on 3 of 24); cited full chains, by lines: 5 gained, 2 lost.
- **Single, `chain` → Tracer**: correctness -0.12 (95% interval -0.52 to +0.29; better on 8, worse on 10 of 24); cited full chains, by lines: 12 gained, 2 lost.
- **Tracer without adapters → Tracer**: correctness +0.15 (95% interval -0.06 to +0.33; better on 8, worse on 2 of 24); cited full chains, by lines: 4 gained, 2 lost.

### What reaches the context, without a model

| Context | Full chains, by file | Against `names` | Required files | Tokens |
|---|---:|---:|---:|---:|
| `names` | 10/24 | +0 −0 | 88/111 | 9,021 |
| `chain` | 16/24 | +8 −2 | 100/111 | 9,020 |
| `walk` | 15/24 | +7 −2 | 98/111 | 9,022 |
| `sections` | 18/24 | +10 −2 | 102/111 | 10,134 |

### By repository

| Repository | Arm | Full chain cited, by lines | Required files cited, by lines | Correctness | Cost, $ | Seconds |
|---|---:|---:|---:|---:|---:|---:|
| Tempo | Single, `names` | 0/8 | 21/35 | 4.56 | 0.0029 | 8.4 |
| Tempo | Single, `chain` | 0/8 | 24/35 | 4.50 | 0.0029 | 8.4 |
| Tempo | Tracer | 5/8 | 31/35 | 3.94 | 0.0074 | 27.1 |
| Tempo | Tracer without adapters | 5/8 | 32/35 | 4.00 | 0.0081 | 30.4 |
| OpenStudy | Single, `names` | 1/8 | 27/36 | 3.75 | 0.0025 | 6.8 |
| OpenStudy | Single, `chain` | 3/8 | 31/36 | 4.00 | 0.0025 | 6.9 |
| OpenStudy | Tracer | 5/8 | 33/36 | 4.56 | 0.0061 | 22.4 |
| OpenStudy | Tracer without adapters | 6/8 | 34/36 | 4.25 | 0.0058 | 21.1 |
| Bucketwise Planner | Single, `names` | 2/8 | 22/40 | 3.50 | 0.0028 | 8.0 |
| Bucketwise Planner | Single, `chain` | 3/8 | 31/40 | 4.44 | 0.0029 | 8.4 |
| Bucketwise Planner | Tracer | 6/8 | 38/40 | 4.06 | 0.0081 | 29.7 |
| Bucketwise Planner | Tracer without adapters | 3/8 | 34/40 | 3.88 | 0.0087 | 29.7 |

### By layer (required places cited, by lines)

| Arm | ui | api | service | data |
|---|---:|---:|---:|---:|
| Single, `names` | 34/46 | 14/25 | 13/23 | 15/28 |
| Single, `chain` | 37/46 | 19/25 | 17/23 | 20/28 |
| Tracer | 41/46 | 23/25 | 22/23 | 25/28 |
| Tracer without adapters | 41/46 | 23/25 | 22/23 | 24/28 |

### Question by question (correctness, cited chain by lines)

| Question | Single, `names` | Single, `chain` | Tracer | Tracer without adapters |
|---|---:|---:|---:|---:|
| th01 | 5.0, 3/5 | 4.5, 4/5 | 4.0, full | 4.0, 4/5 |
| th02 | 5.0, 2/3 | 5.0, 2/3 | 4.0, 3/3 | 4.0, 3/3 |
| th03 | 5.0, 3/5 | 5.0, 4/5 | 5.0, full | 5.0, full |
| th04 | 4.5, 2/4 | 5.0, 3/4 | 4.5, full | 5.0, full |
| th05 | 4.5, 2/6 | 4.5, 2/6 | 3.0, 2/6 | 3.0, 4/6 |
| th06 | 2.5, 2/4 | 3.0, 2/4 | 2.5, full | 2.5, full |
| th07 | 5.0, 4/4 | 4.0, 4/4 | 5.0, 4/4 | 5.0, full |
| th08 | 5.0, 3/4 | 5.0, 3/4 | 3.5, full | 3.5, full |
| oh01 | 3.0, 3/4 | 3.0, full | 5.0, 3/4 | 4.5, 3/4 |
| oh02 | 4.0, 4/5 | 4.5, 4/5 | 5.0, 4/5 | 4.5, full |
| oh03 | 3.5, 3/5 | 5.0, 4/5 | 5.0, full | 5.0, full |
| oh04 | 3.0, 3/4 | 3.5, full | 4.0, full | 4.0, full |
| oh05 | 3.0, 4/5 | 3.0, full | 4.0, 4/5 | 3.0, 4/5 |
| oh06 | 5.0, 3/5 | 5.0, 4/5 | 5.0, full | 5.0, full |
| oh07 | 4.0, 3/4 | 4.0, 3/4 | 4.5, full | 4.0, full |
| oh08 | 4.5, full | 4.0, 3/4 | 4.0, full | 4.0, full |
| bh01 | 5.0, 3/5 | 5.0, 4/5 | 3.5, full | 5.0, full |
| bh02 | 2.5, 1/4 | 3.0, 1/4 | 5.0, full | 4.0, full |
| bh03 | 4.0, full | 5.0, 4/5 | 3.0, 4/5 | 3.0, 4/5 |
| bh04 | 4.0, 3/5 | 4.5, full | 4.5, full | 4.0, full |
| bh05 | 2.0, 0/5 | 3.0, 2/5 | 3.5, 4/5 | 3.5, 3/5 |
| bh06 | 3.0, full | 5.0, full | 4.0, full | 3.0, 3/4 |
| bh07 | 3.0, 4/7 | 5.0, full | 4.0, full | 4.0, 6/7 |
| bh08 | 4.5, 2/5 | 5.0, 4/5 | 5.0, full | 4.5, 4/5 |

### Chains called complete, and where the links point

| Arm | Called `complete` | Of these a required file is not cited | Links in a required file | in a helpful one | in none of the labels |
|---|---:|---:|---:|---:|---:|
| Tracer | 21 | 3 (`oh01`, `oh02`, `oh05`) | 171 | 40 | 24 |
| Tracer without adapters | 17 | 4 (`th01`, `oh01`, `oh05`, `bh07`) | 176 | 34 | 17 |

### Answers with a correctness of 2 or less

| Question | Arm | Correctness | Cause | What happened |
|---|---:|---:|---:|---:|
| bh05 | Single, `names` | 2.0 | not reached | The context held the use case but not the lines of the calculation (interest, minimums, extra amount, order of the debts); the answer says so itself. |

### The error of a mean

| Arm | Answers | Mean | Standard deviation | Error of a mean over 24 |
|---|---:|---:|---:|---:|
| Single, `names` | 24 | 3.94 | 0.97 | 0.20 |
| Single, `chain` | 24 | 4.31 | 0.81 | 0.16 |
| Tracer | 24 | 4.19 | 0.75 | 0.15 |
| Tracer without adapters | 24 | 4.04 | 0.76 | 0.16 |

## Stage 1: the 15 control questions

| Measure | Single answer | Tracer `t2` | Tracer `t3` | `t3` told by Sonnet | `t3` told by Haiku |
|---|---:|---:|---:|---:|---:|
| Required files reached, by file | 73/82 | 77/82 | 79/82 | 61/64 | 79/82 |
| Full chain reached, by file | 9/15 | 11/15 | 12/15 | 8/11 | 12/15 |
| Required files reached, by lines | 69/82 | 76/82 | 77/82 | 60/64 | 77/82 |
| Full chain reached, by lines | 5/15 | 10/15 | 10/15 | 7/11 | 10/15 |
| Required files cited, by file | 68/82 | 76/82 | 78/82 | 60/64 | 78/82 |
| Full chain cited, by file | 6/15 | 10/15 | 11/15 | 7/11 | 11/15 |
| Required files cited, by lines | 66/82 | 73/82 | 76/82 | 59/64 | 76/82 |
| Full chain cited, by lines | 4/15 | 8/15 | 9/15 | 6/11 | 9/15 |
| Correctness (1–5) | 4.07 | 3.97 | 4.47 | 4.32 | 4.43 |
| Groundedness (1–5) | 4.53 | 4.57 | 4.20 | 4.27 | 4.30 |
| Citations (1–5) | 4.20 | 4.23 | 4.07 | 4.14 | 4.00 |
| Answers with a correctness of 2 or less | 0/15 | 0/15 | 0/15 | 0/11 | 0/15 |
| Words of the answer | 310 | 270 | 445 | 488 | 574 |
| Requests to the model | 1.0 | 5.0 | 6.3 | 7.1 | 7.3 |
| Cost of a question, $ | 0.0028 | 0.0062 | 0.0081 | 0.0324 | 0.0096 |
| Seconds, mean | 8.4 | 22.1 | 30.6 | 40.2 | 40.2 |
| Seconds, median | 8.8 | 21.9 | 28.7 | 36.1 | 36.5 |
| Cut or ended early | 0 | 0 | 0 | 0 | 0 |

### Pair by pair

- **Tracer `t2` → Tracer `t3`**: correctness +0.50 (95% interval +0.30 to +0.70; better on 12, worse on 1 of 15); cited full chains, by lines: 2 gained, 1 lost.
- **Single answer → Tracer `t3`**: correctness +0.40 (95% interval +0.13 to +0.67; better on 8, worse on 1 of 15); cited full chains, by lines: 5 gained, 0 lost.
- **Tracer `t3` → `t3` told by Haiku**: correctness -0.03 (95% interval -0.23 to +0.13; better on 3, worse on 3 of 15); cited full chains, by lines: 0 gained, 0 lost.
- **`t3` told by Haiku → `t3` told by Sonnet**: correctness -0.05 (95% interval -0.27 to +0.23; better on 1, worse on 3 of 11); cited full chains, by lines: 0 gained, 0 lost.

### By repository

| Repository | Arm | Full chain cited, by lines | Required files cited, by lines | Correctness | Cost, $ | Seconds |
|---|---:|---:|---:|---:|---:|---:|
| Tempo | Single answer | 0/5 | 17/25 | 4.10 | 0.0031 | 9.3 |
| Tempo | Tracer `t2` | 2/5 | 21/25 | 4.10 | 0.0069 | 23.6 |
| Tempo | Tracer `t3` | 2/5 | 22/25 | 4.50 | 0.0099 | 36.0 |
| Tempo | `t3` told by Sonnet | 2/4 | 18/20 | 4.38 | 0.0414 | 46.0 |
| Tempo | `t3` told by Haiku | 2/5 | 22/25 | 4.60 | 0.0119 | 47.7 |
| OpenStudy | Single answer | 1/5 | 24/29 | 4.30 | 0.0025 | 7.3 |
| OpenStudy | Tracer `t2` | 3/5 | 26/29 | 4.10 | 0.0053 | 20.1 |
| OpenStudy | Tracer `t3` | 3/5 | 27/29 | 4.60 | 0.0067 | 26.8 |
| OpenStudy | `t3` told by Sonnet | 2/4 | 22/24 | 4.38 | 0.0257 | 35.9 |
| OpenStudy | `t3` told by Haiku | 3/5 | 27/29 | 4.30 | 0.0079 | 35.3 |
| Bucketwise Planner | Single answer | 3/5 | 25/28 | 3.80 | 0.0028 | 8.4 |
| Bucketwise Planner | Tracer `t2` | 3/5 | 26/28 | 3.70 | 0.0065 | 22.6 |
| Bucketwise Planner | Tracer `t3` | 4/5 | 27/28 | 4.30 | 0.0077 | 28.9 |
| Bucketwise Planner | `t3` told by Sonnet | 2/3 | 19/20 | 4.17 | 0.0292 | 38.0 |
| Bucketwise Planner | `t3` told by Haiku | 4/5 | 27/28 | 4.40 | 0.0090 | 37.8 |

### By layer (required places cited, by lines)

| Arm | ui | api | service | data |
|---|---:|---:|---:|---:|
| Single answer | 30/35 | 14/18 | 11/17 | 14/19 |
| Tracer `t2` | 32/35 | 17/18 | 14/17 | 16/19 |
| Tracer `t3` | 32/35 | 17/18 | 16/17 | 18/19 |
| `t3` told by Sonnet | 27/29 | 13/14 | 10/11 | 14/15 |
| `t3` told by Haiku | 32/35 | 17/18 | 16/17 | 18/19 |

### Question by question (correctness, cited chain by lines)

| Question | Single answer | Tracer `t2` | Tracer `t3` | `t3` told by Sonnet | `t3` told by Haiku |
|---|---:|---:|---:|---:|---:|
| t09 | 5.0, 5/7 | 4.0, 4/7 | 5.0, 6/7 | 5.0, 6/7 | 5.0, 6/7 |
| o11 | 4.0, 5/6 | 4.0, 5/6 | 4.0, 5/6 | 3.5, 5/6 | 3.5, 5/6 |
| b14 | 3.0, 6/8 | 3.5, 7/8 | 4.0, 7/8 | 4.0, 7/8 | 4.0, 7/8 |
| t03 | 4.0, 4/5 | 3.0, 4/5 | 4.0, full | 3.5, full | 4.0, full |
| o04 | 3.5, 4/5 | 4.0, full | 4.5, full | 4.0, full | 4.5, full |
| b01 | 4.5, full | 4.5, full | 5.0, full | 4.5, full | 5.0, full |
| t12 | 3.0, 3/4 | 4.0, full | 3.5, full | 4.0, full | 4.0, full |
| o06 | 4.0, full | 4.0, full | 4.5, full | 5.0, full | 5.0, full |
| b11 | 3.5, full | 3.5, full | 4.0, full | 4.0, full | 4.0, full |
| t13 | 3.5, 1/4 | 5.0, full | 5.0, 3/4 | 5.0, 3/4 | 5.0, 3/4 |
| o07 | 5.0, 7/9 | 4.0, 7/9 | 5.0, 8/9 | 5.0, 8/9 | 4.0, 8/9 |
| b10 | 5.0, full | 4.0, full | 4.5, full | – | 5.0, full |
| t10 | 5.0, 4/5 | 4.5, 5/5 | 5.0, 4/5 | – | 5.0, 4/5 |
| o15 | 5.0, 4/5 | 4.5, full | 5.0, full | – | 4.5, full |
| b09 | 3.0, 3/4 | 3.0, 3/4 | 4.0, full | – | 4.0, full |

### Chains called complete, and where the links point

| Arm | Called `complete` | Of these a required file is not cited | Links in a required file | in a helpful one | in none of the labels |
|---|---:|---:|---:|---:|---:|
| Tracer `t2` | 14 | 5 (`t09`, `o11`, `b14`, `t03`, `o07`) | 121 | 29 | 2 |
| Tracer `t3` | 10 | 3 (`b14`, `t13`, `o07`) | 136 | 28 | 12 |

### Answers with a correctness of 2 or less

No answer has a correctness of 2 or less.

### The error of a mean

| Arm | Answers | Mean | Standard deviation | Error of a mean over 24 |
|---|---:|---:|---:|---:|
| Single answer | 15 | 4.07 | 0.80 | 0.16 |
| Tracer `t2` | 15 | 3.97 | 0.55 | 0.11 |
| Tracer `t3` | 15 | 4.47 | 0.52 | 0.11 |
| `t3` told by Sonnet | 11 | 4.32 | 0.60 | 0.12 |
| `t3` told by Haiku | 15 | 4.43 | 0.53 | 0.11 |

### The rules of stage 1

- **Frozen tracer:** `t3`: cited full chains +1 (at least −1), correctness +0.50 (at least −0.25).
- **Sections (SQL, YAML):** go on to the held-out set: 2 full chains gained (`o10`, `o11`), 0 lost; required files 206 → 209, tokens of a context 9,001 → 10,105.
