# Documentation in the context of a question (sprint 23)

The rule is in [eval/README.md](../eval/README.md), committed before measuring. 60 code golden questions (FastAPI and click) and 16 documentation questions; contexts only, no answers.

## The candidates

*Lose*: code questions whose context loses an expected file or symbol that it has without documentation (any loss drops the candidate). *Changed*: code questions whose context text differs. *File* and *section hits*: documentation questions whose context holds an expected file or section; a candidate needs 13 file hits.

| Candidate | Lose | Changed | File hits | Section hits |
|---|---:|---:|---:|---:|
| off | 0 | 0 | 0/16 | 0/16 |
| gate -0.10 | 4 | 42 | 16/16 | 14/16 |
| gate -0.09 | 4 | 40 | 16/16 | 14/16 |
| gate -0.08 | 4 | 39 | 16/16 | 14/16 |
| gate -0.07 | 4 | 37 | 16/16 | 14/16 |
| gate -0.06 | 4 | 36 | 16/16 | 14/16 |
| gate -0.05 | 4 | 33 | 16/16 | 14/16 |
| gate -0.04 | 3 | 26 | 15/16 | 13/16 |
| gate -0.03 | 3 | 22 | 15/16 | 13/16 |
| gate -0.02 | 2 | 16 | 15/16 | 13/16 |
| gate -0.01 | 1 | 11 | 15/16 | 13/16 |
| gate +0.00 | 1 | 8 | 15/16 | 13/16 |
| gate +0.01 | 0 | 5 | 15/16 | 13/16 |
| gate +0.02 | 0 | 4 | 15/16 | 13/16 |
| gate +0.03 | 0 | 3 | 14/16 | 12/16 |
| gate +0.04 | 0 | 2 | 13/16 | 11/16 |
| gate +0.05 | 0 | 1 | 13/16 | 11/16 |
| gate +0.06 | 0 | 1 | 12/16 | 10/16 |
| gate +0.07 | 0 | 1 | 10/16 | 8/16 |
| gate +0.08 | 0 | 1 | 9/16 | 7/16 |
| gate +0.09 | 0 | 0 | 9/16 | 7/16 |
| gate +0.10 | 0 | 0 | 8/16 | 6/16 |
| share | 4 | 60 | 16/16 | 14/16 |
| extra | 0 | 60 | 16/16 | 14/16 |

**The rule chooses: extra.** Whether it becomes the default is settled by steps 4 and 5 of the rule (the held-out questions; a check of answers when the code questions' context changes); what happened is recorded in [eval/README.md](../eval/README.md).

## The documentation alone

The search of the documentation collection for the documentation questions. It chooses nothing.

| Search | Counted by | Hit@5 | Hit@10 | MRR |
|---|---|---:|---:|---:|
| dense | file | 16/16 | 16/16 | 0.922 |
| dense | section | 16/16 | 16/16 | 0.731 |
| sparse | file | 15/16 | 15/16 | 0.865 |
| sparse | section | 13/16 | 13/16 | 0.690 |
| hybrid | file | 16/16 | 16/16 | 0.938 |
| hybrid | section | 14/16 | 16/16 | 0.768 |

## Limitations

- **The writer of the documentation set was not blind to the project.** The tool the subagent ran in had loaded this project's `CLAUDE.md`, recent commit titles and excerpts of the owner's messages, with the plan for this set, into its session. They hold no question, code or result, and it said it did not use them; its tool calls were not read back. The results on these questions are worth less than those of a set written by someone who knew nothing.
- The set is small (16 questions), and the candidate was chosen on it, so what it says about that candidate flatters it.
