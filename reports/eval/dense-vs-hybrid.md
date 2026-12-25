# Evaluation comparison

**A**: `20261225-174331-dense-08e5e01` (dense, code 08e5e01, 2026-12-25T17:43:31+00:00)

**B**: `20261225-174348-hybrid-08e5e01` (hybrid, code 08e5e01, 2026-12-25T17:43:48+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 24/30 (80%) | 27/30 (90%) | +3 |
| Hit@10 | 26/30 (87%) | 28/30 (93%) | +2 |
| Recall@5 | 0.644 | 0.736 | +0.092 |
| Recall@10 | 0.736 | 0.769 | +0.033 |
| MRR | 0.766 | 0.855 | +0.089 |
| Place hit@10 | 24/30 (80%) | 23/30 (77%) | -1 |

Won 2, lost 0; of those found by both, better rank 3, worse rank 0, same rank or missed by both 25.

Found by both: 26. Only by A: 0. Only by B: 2. By neither: 2. By at least one: 28 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 6 -> 6 | 1.000 -> 1.000 | 0.861 -> 1.000 |
| how_it_works | 6 | 6 -> 6 | 0.833 -> 0.833 | 1.000 -> 1.000 |
| flow | 6 | 3 -> 5 | 0.306 -> 0.431 | 0.500 -> 0.607 |
| dependencies | 6 | 6 -> 6 | 1.000 -> 1.000 | 0.852 -> 0.917 |
| multi_file | 6 | 5 -> 5 | 0.542 -> 0.583 | 0.617 -> 0.750 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 15 -> 17 | 0.675 -> 0.715 | 0.699 -> 0.797 |
| tests | 8 | 8 -> 8 | 1.000 -> 0.969 | 1.000 -> 1.000 |
| mixed | 3 | 3 -> 3 | 0.417 -> 0.583 | 0.567 -> 0.833 |

## Questions won (2)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g08 | flow | source | - | 2 | What is the path from a request failing parameter validation to the client re... |
| g24 | flow | source | - | 7 | What happens to a plain synchronous generator dependency that uses yield, fro... |

## Questions lost (0)

None.

## Better rank in B (3)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g03 | definition | source | 6 | 1 | Where is SecurityScopes defined and what attributes does an instance expose? |
| g12 | dependencies | source | 9 | 2 | If an APIRouter is created with dependencies, included into an app with more ... |
| g30 | multi_file | mixed | 5 | 1 | How does a dependency that declares a SecurityScopes parameter receive the co... |

## Worse rank in B (0)

None.
