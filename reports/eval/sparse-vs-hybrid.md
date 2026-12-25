# Evaluation comparison

**A**: `20261225-174339-sparse-08e5e01` (sparse, code 08e5e01, 2026-12-25T17:43:39+00:00)

**B**: `20261225-174348-hybrid-08e5e01` (hybrid, code 08e5e01, 2026-12-25T17:43:48+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 18/30 (60%) | 27/30 (90%) | +9 |
| Hit@10 | 22/30 (73%) | 28/30 (93%) | +6 |
| Recall@5 | 0.442 | 0.736 | +0.294 |
| Recall@10 | 0.569 | 0.769 | +0.200 |
| MRR | 0.516 | 0.855 | +0.339 |
| Place hit@10 | 16/30 (53%) | 23/30 (77%) | +7 |

Won 6, lost 0; of those found by both, better rank 8, worse rank 3, same rank or missed by both 13.

Found by both: 22. Only by A: 0. Only by B: 6. By neither: 2. By at least one: 28 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 4 -> 6 | 0.667 -> 1.000 | 0.472 -> 1.000 |
| how_it_works | 6 | 5 -> 6 | 0.667 -> 0.833 | 0.694 -> 1.000 |
| flow | 6 | 5 -> 5 | 0.431 -> 0.431 | 0.440 -> 0.607 |
| dependencies | 6 | 4 -> 6 | 0.583 -> 1.000 | 0.389 -> 0.917 |
| multi_file | 6 | 4 -> 5 | 0.500 -> 0.583 | 0.583 -> 0.750 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 14 -> 17 | 0.531 -> 0.715 | 0.516 -> 0.797 |
| tests | 8 | 6 -> 8 | 0.719 -> 0.969 | 0.458 -> 1.000 |
| mixed | 3 | 2 -> 3 | 0.417 -> 0.583 | 0.667 -> 0.833 |

## Questions won (6)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g01 | definition | source | - | 1 | Where is the container class defined that records everything FastAPI learns a... |
| g02 | definition | source | - | 1 | Which helper decides whether a response with a given status code is allowed t... |
| g05 | how_it_works | source | - | 1 | How does FastAPI decide, for each parameter of a path operation function, whe... |
| g10 | dependencies | tests | - | 1 | Which dependencies does the endpoint that opts out of caching declare, and do... |
| g26 | dependencies | tests | - | 1 | For a WebSocket route on an APIRouter that is included in the app with its ow... |
| g29 | multi_file | mixed | - | 2 | Why is a dependency used in several places of one request executed only once,... |

## Questions lost (0)

None.

## Better rank in B (8)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g03 | definition | source | 2 | 1 | Where is SecurityScopes defined and what attributes does an instance expose? |
| g06 | how_it_works | tests | 6 | 1 | For a dependency that uses yield, what does the scope argument of Depends cha... |
| g07 | flow | source | 4 | 1 | Walk through what happens inside a path operation from the moment a JSON POST... |
| g09 | flow | source | 7 | 1 | When I write @app.get("/items") above a function, what chain of calls registe... |
| g18 | definition | tests | 3 | 1 | Which dependency in the test suite reads a value stored on the application st... |
| g25 | dependencies | tests | 6 | 1 | Which dependencies does the user endpoint declare in the security override te... |
| g27 | dependencies | source | 6 | 1 | How are dependencies listed in a decorator's dependencies argument, which hav... |
| g28 | multi_file | source | 2 | 1 | When I call include_router on the FastAPI app with a dependencies list, where... |

## Worse rank in B (3)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g08 | flow | source | 1 | 2 | What is the path from a request failing parameter validation to the client re... |
| g12 | dependencies | source | 1 | 2 | If an APIRouter is created with dependencies, included into an app with more ... |
| g24 | flow | source | 4 | 7 | What happens to a plain synchronous generator dependency that uses yield, fro... |
