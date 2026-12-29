# Answers with documentation in the context (sprint 23)

The rule is in [eval/README.md](../eval/README.md), committed before the first answer. Answers and judge: `claude-haiku-5-5`; every answer is judged 2 times and a question's score is the mean of its correctness scores. *off* is the context of today, *extra* adds documentation on top of it. Made by `python -m coderag.eval.docs_answers`; the records are in [eval/docs_answers/](eval/docs_answers/). Paid in the run that wrote this: $0.7932.

## Correctness

| Set | Questions | off | extra | Difference | 95% interval | Up | Down |
|---|---:|---:|---:|---:|---:|---:|---:|
| documentation | 16 | 2.38 | 4.16 | +1.781 | +1.28 to +2.28 | 15 | 0 |
| click | 10 | 3.85 | 3.85 | +0.000 | -0.30 to +0.30 | 2 | 2 |
| FastAPI golden | 50 | 3.62 | 3.73 | +0.110 | +0.03 to +0.20 | 12 | 3 |
| held-out | 25 | 4.30 | 4.28 | -0.020 | -0.18 to +0.14 | 4 | 4 |

## The rule

| Check | Result | Found |
|---|---|---|
| FastAPI golden: mean difference | holds | +0.110, needed -0.10 |
| click: mean difference | holds | +0.000, needed -0.20 |
| held-out: mean difference | holds | -0.020, needed -0.10 |
| documentation: mean difference | holds | +1.781, needed +0.50 |
| code questions: at most 3 drop by 2 points or more | holds | 0 |

**The rule holds: `extra` becomes the default.**

## Questions whose score moved by a point or more

| Set | Question | off | extra |
|---|---|---:|---:|
| documentation | d01 | 1.0 | 3.0 |
| documentation | d02 | 2.0 | 5.0 |
| documentation | d03 | 1.0 | 3.0 |
| documentation | d04 | 2.0 | 5.0 |
| documentation | d05 | 3.0 | 4.0 |
| documentation | d06 | 3.0 | 5.0 |
| documentation | d08 | 2.0 | 3.0 |
| documentation | d09 | 2.0 | 4.0 |
| documentation | d10 | 2.5 | 5.0 |
| documentation | d11 | 1.0 | 3.0 |
| documentation | d12 | 3.0 | 5.0 |
| documentation | d13 | 3.0 | 4.0 |
| documentation | d15 | 1.0 | 5.0 |
| click | c03 | 5.0 | 4.0 |
| click | c10 | 3.0 | 4.0 |
| FastAPI golden | g30 | 2.0 | 3.0 |
| FastAPI golden | g46 | 3.0 | 4.0 |
| held-out | h07 | 3.0 | 4.0 |
| held-out | h12 | 4.0 | 3.0 |
| held-out | h23 | 4.0 | 3.0 |

## Reported, not used

| Set | Arm | Groundedness | Citations | Invalid citations | Not found | Context tokens | Answer cost (list price) |
|---|---|---:|---:|---:|---:|---:|---:|
| documentation | off | 4.47 | 4.06 | 0 | 4 | 7,973 | $0.0021 |
| documentation | extra | 4.62 | 4.62 | 1 | 0 | 9,222 | $0.0022 |
| click | off | 4.70 | 4.55 | 1 | 0 | 7,982 | $0.0022 |
| click | extra | 4.65 | 4.40 | 1 | 0 | 9,302 | $0.0024 |
| FastAPI golden | off | 4.74 | 4.38 | 5 | 1 | 7,973 | $0.0022 |
| FastAPI golden | extra | 4.70 | 4.38 | 4 | 1 | 9,266 | $0.0025 |
| held-out | off | 4.68 | 4.46 | 2 | 0 | 7,971 | $0.0022 |
| held-out | extra | 4.72 | 4.62 | 0 | 0 | 9,237 | $0.0024 |

## Limitations

- **The writers of the documentation set and of its key points were not blind to the project.** The tool they ran in had loaded the project's `CLAUDE.md`, recent commit titles and messages of the owner into their sessions: for the questions, excerpts with the plan for the set; for the key points, the message approving this check and asking for its rule. Neither saw a result, and both say they used none of it; their tool calls were not read back ([eval/README.md](../eval/README.md)). The gain measured on the documentation questions is worth less than that of a set written blind.
- The judge and the answering model are the same Claude model, and no person scored anything ([reports/judge-reliability.md](judge-reliability.md)).
- One writing of each answer: a difference of a point on one question can be chance.
