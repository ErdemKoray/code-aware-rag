# Evaluation comparison

**A**: `20261227-234403-dense-52fd6f7` (dense, code 52fd6f7, 2026-12-27T23:44:03+00:00)

**B**: `20261227-234418-hybrid-52fd6f7` (hybrid, code 52fd6f7, 2026-12-27T23:44:18+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 25/30 (83%) | 27/30 (90%) | +2 |
| Hit@10 | 26/30 (87%) | 28/30 (93%) | +2 |
| Recall@5 | 0.669 | 0.744 | +0.075 |
| Recall@10 | 0.728 | 0.778 | +0.050 |
| MRR | 0.764 | 0.844 | +0.080 |
| Place hit@10 | 23/30 (77%) | 25/30 (83%) | +2 |

Won 2, lost 0; of those found by both, better rank 4, worse rank 2, same rank or missed by both 22.

Found by both: 26. Only by A: 0. Only by B: 2. By neither: 2. By at least one: 28 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 6 -> 6 | 1.000 -> 1.000 | 1.000 -> 1.000 |
| how_it_works | 6 | 6 -> 6 | 0.833 -> 0.833 | 1.000 -> 1.000 |
| flow | 6 | 3 -> 5 | 0.264 -> 0.472 | 0.417 -> 0.690 |
| dependencies | 6 | 6 -> 6 | 0.917 -> 0.917 | 0.833 -> 0.806 |
| multi_file | 6 | 5 -> 5 | 0.625 -> 0.667 | 0.572 -> 0.722 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 15 -> 17 | 0.636 -> 0.702 | 0.711 -> 0.850 |
| tests | 8 | 8 -> 8 | 1.000 -> 0.969 | 1.000 -> 0.854 |
| mixed | 3 | 3 -> 3 | 0.583 -> 0.750 | 0.478 -> 0.778 |

## Questions won (2)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g07 | flow | source | - | 1 | Walk through what happens inside a path operation from the moment a JSON POST... |
| g24 | flow | source | - | 7 | What happens to a plain synchronous generator dependency that uses yield, fro... |

## Questions lost (0)

None.

## Better rank in B (4)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g09 | flow | source | 2 | 1 | When I write @app.get("/items") above a function, what chain of calls registe... |
| g12 | dependencies | source | 2 | 1 | If an APIRouter is created with dependencies, included into an app with more ... |
| g27 | dependencies | source | 2 | 1 | How are dependencies listed in a decorator's dependencies argument, which hav... |
| g30 | multi_file | mixed | 10 | 1 | How does a dependency that declares a SecurityScopes parameter receive the co... |

## Worse rank in B (2)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g10 | dependencies | tests | 1 | 2 | Which dependencies does the endpoint that opts out of caching declare, and do... |
| g26 | dependencies | tests | 1 | 3 | For a WebSocket route on an APIRouter that is included in the app with its ow... |
