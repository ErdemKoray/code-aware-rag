# Evaluation comparison

**A**: `20261227-225621-hybrid-0e5c38d` (hybrid, code 0e5c38d, 2026-12-27T22:56:21+00:00)

**B**: `20261227-225606-hybrid-0e5c38d` (hybrid, code 0e5c38d, 2026-12-27T22:56:06+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 27/30 (90%) | 27/30 (90%) | +0 |
| Hit@10 | 28/30 (93%) | 28/30 (93%) | +0 |
| Recall@5 | 0.736 | 0.744 | +0.008 |
| Recall@10 | 0.769 | 0.778 | +0.009 |
| MRR | 0.855 | 0.844 | -0.011 |
| Place hit@10 | 23/30 (77%) | 25/30 (83%) | +2 |

Won 0, lost 0; of those found by both, better rank 2, worse rank 3, same rank or missed by both 25.

Found by both: 28. Only by A: 0. Only by B: 0. By neither: 2. By at least one: 28 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 6 -> 6 | 1.000 -> 1.000 | 1.000 -> 1.000 |
| how_it_works | 6 | 6 -> 6 | 0.833 -> 0.833 | 1.000 -> 1.000 |
| flow | 6 | 5 -> 5 | 0.431 -> 0.472 | 0.607 -> 0.690 |
| dependencies | 6 | 6 -> 6 | 1.000 -> 0.917 | 0.917 -> 0.806 |
| multi_file | 6 | 5 -> 5 | 0.583 -> 0.667 | 0.750 -> 0.722 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 17 -> 17 | 0.715 -> 0.702 | 0.797 -> 0.850 |
| tests | 8 | 8 -> 8 | 0.969 -> 0.969 | 1.000 -> 0.854 |
| mixed | 3 | 3 -> 3 | 0.583 -> 0.750 | 0.833 -> 0.778 |

## Questions won (0)

None.

## Questions lost (0)

None.

## Better rank in B (2)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g08 | flow | source | 2 | 1 | What is the path from a request failing parameter validation to the client re... |
| g12 | dependencies | source | 2 | 1 | If an APIRouter is created with dependencies, included into an app with more ... |

## Worse rank in B (3)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g10 | dependencies | tests | 1 | 2 | Which dependencies does the endpoint that opts out of caching declare, and do... |
| g26 | dependencies | tests | 1 | 3 | For a WebSocket route on an APIRouter that is included in the app with its ow... |
| g29 | multi_file | mixed | 2 | 3 | Why is a dependency used in several places of one request executed only once,... |
