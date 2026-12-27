# Evaluation comparison

**A**: `20261227-224659-hybrid-rerank-7a3f122` (hybrid-rerank, code 7a3f122, 2026-12-27T22:46:59+00:00)

**B**: `20261227-224718-hybrid-rerank-7a3f122` (hybrid-rerank, code 7a3f122, 2026-12-27T22:47:18+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 25/30 (83%) | 25/30 (83%) | +0 |
| Hit@10 | 26/30 (87%) | 26/30 (87%) | +0 |
| Recall@5 | 0.739 | 0.731 | -0.008 |
| Recall@10 | 0.772 | 0.772 | +0.000 |
| MRR | 0.761 | 0.748 | -0.013 |
| Place hit@10 | 25/30 (83%) | 25/30 (83%) | +0 |

Won 0, lost 0; of those found by both, better rank 0, worse rank 3, same rank or missed by both 27.

Found by both: 26. Only by A: 0. Only by B: 0. By neither: 4. By at least one: 26 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 6 -> 6 | 1.000 -> 1.000 | 1.000 -> 1.000 |
| how_it_works | 6 | 6 -> 6 | 0.833 -> 0.833 | 0.917 -> 0.875 |
| flow | 6 | 3 -> 3 | 0.361 -> 0.361 | 0.500 -> 0.500 |
| dependencies | 6 | 6 -> 6 | 1.000 -> 1.000 | 0.750 -> 0.727 |
| multi_file | 6 | 5 -> 5 | 0.667 -> 0.667 | 0.639 -> 0.639 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 15 -> 15 | 0.693 -> 0.693 | 0.754 -> 0.750 |
| tests | 8 | 8 -> 8 | 1.000 -> 1.000 | 0.833 -> 0.795 |
| mixed | 3 | 3 -> 3 | 0.667 -> 0.667 | 0.611 -> 0.611 |

## Questions won (0)

None.

## Questions lost (0)

None.

## Better rank in B (0)

None.

## Worse rank in B (3)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g06 | how_it_works | tests | 2 | 4 | For a dependency that uses yield, what does the scope argument of Depends cha... |
| g12 | dependencies | source | 3 | 4 | If an APIRouter is created with dependencies, included into an app with more ... |
| g26 | dependencies | tests | 6 | 9 | For a WebSocket route on an APIRouter that is included in the app with its ow... |
