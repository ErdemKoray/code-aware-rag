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
