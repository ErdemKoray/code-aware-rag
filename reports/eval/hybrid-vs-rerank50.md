# Evaluation comparison

**A**: `20261227-224639-hybrid-7a3f122` (hybrid, code 7a3f122, 2026-12-27T22:46:39+00:00)

**B**: `20261227-224711-hybrid-rerank-7a3f122` (hybrid-rerank, code 7a3f122, 2026-12-27T22:47:11+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 27/30 (90%) | 26/30 (87%) | -1 |
| Hit@10 | 28/30 (93%) | 28/30 (93%) | +0 |
| Recall@5 | 0.736 | 0.747 | +0.011 |
| Recall@10 | 0.769 | 0.808 | +0.039 |
| MRR | 0.855 | 0.797 | -0.058 |
| Place hit@10 | 23/30 (77%) | 28/30 (93%) | +5 |

Won 1, lost 1; of those found by both, better rank 1, worse rank 5, same rank or missed by both 22.

Found by both: 27. Only by A: 1. Only by B: 1. By neither: 1. By at least one: 29 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 6 -> 6 | 1.000 -> 1.000 | 1.000 -> 1.000 |
| how_it_works | 6 | 6 -> 6 | 0.833 -> 0.833 | 1.000 -> 0.917 |
| flow | 6 | 5 -> 4 | 0.431 -> 0.444 | 0.607 -> 0.667 |
| dependencies | 6 | 6 -> 6 | 1.000 -> 1.000 | 0.917 -> 0.741 |
| multi_file | 6 | 5 -> 6 | 0.583 -> 0.764 | 0.750 -> 0.663 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 17 -> 17 | 0.715 -> 0.737 | 0.797 -> 0.815 |
| tests | 8 | 8 -> 8 | 0.969 -> 1.000 | 1.000 -> 0.826 |
| mixed | 3 | 3 -> 3 | 0.583 -> 0.750 | 0.833 -> 0.611 |

## Questions won (1)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g14 | multi_file | source | - | 7 | When a test sets app.dependency_overrides[original] = replacement, how does t... |

## Questions lost (1)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g24 | flow | source | 7 | - | What happens to a plain synchronous generator dependency that uses yield, fro... |

## Better rank in B (1)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g08 | flow | source | 2 | 1 | What is the path from a request failing parameter validation to the client re... |

## Worse rank in B (5)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g06 | how_it_works | tests | 1 | 2 | For a dependency that uses yield, what does the scope argument of Depends cha... |
| g12 | dependencies | source | 2 | 3 | If an APIRouter is created with dependencies, included into an app with more ... |
| g26 | dependencies | tests | 1 | 9 | For a WebSocket route on an APIRouter that is included in the app with its ow... |
| g29 | multi_file | mixed | 2 | 3 | Why is a dependency used in several places of one request executed only once,... |
| g30 | multi_file | mixed | 1 | 2 | How does a dependency that declares a SecurityScopes parameter receive the co... |
