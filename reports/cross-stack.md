# The cross-stack evaluation (sprint 32)

Written by `python -m coderag.eval.flow_run report` from the records in `reports/eval/flow/`. What is compared and by which rule was committed before the measurement ([eval/README.md](../eval/README.md), "The cross-stack evaluation (sprint 32)").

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
