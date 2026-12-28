# Evaluation comparison

**A**: `20261227-234403-dense-52fd6f7` (dense, code 52fd6f7, 2026-12-27T23:44:03+00:00)

**B**: `20261227-234410-sparse-52fd6f7` (sparse, code 52fd6f7, 2026-12-27T23:44:10+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 25/30 (83%) | 18/30 (60%) | -7 |
| Hit@10 | 26/30 (87%) | 22/30 (73%) | -4 |
| Recall@5 | 0.669 | 0.442 | -0.227 |
| Recall@10 | 0.728 | 0.569 | -0.159 |
| MRR | 0.764 | 0.516 | -0.248 |
| Place hit@10 | 23/30 (77%) | 16/30 (53%) | -7 |

Won 2, lost 6; of those found by both, better rank 2, worse rank 7, same rank or missed by both 13.

Found by both: 20. Only by A: 6. Only by B: 2. By neither: 2. By at least one: 28 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 6 -> 4 | 1.000 -> 0.667 | 1.000 -> 0.472 |
| how_it_works | 6 | 6 -> 5 | 0.833 -> 0.667 | 1.000 -> 0.694 |
| flow | 6 | 3 -> 5 | 0.264 -> 0.431 | 0.417 -> 0.440 |
| dependencies | 6 | 6 -> 4 | 0.917 -> 0.583 | 0.833 -> 0.389 |
| multi_file | 6 | 5 -> 4 | 0.625 -> 0.500 | 0.572 -> 0.583 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 15 -> 14 | 0.636 -> 0.531 | 0.711 -> 0.516 |
| tests | 8 | 8 -> 6 | 1.000 -> 0.719 | 1.000 -> 0.458 |
| mixed | 3 | 3 -> 2 | 0.583 -> 0.417 | 0.478 -> 0.667 |

## Questions won (2)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g07 | flow | source | - | 4 | Walk through what happens inside a path operation from the moment a JSON POST... |
| g24 | flow | source | - | 4 | What happens to a plain synchronous generator dependency that uses yield, fro... |

## Questions lost (6)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g01 | definition | source | 1 | - | Where is the container class defined that records everything FastAPI learns a... |
| g02 | definition | source | 1 | - | Which helper decides whether a response with a given status code is allowed t... |
| g05 | how_it_works | source | 1 | - | How does FastAPI decide, for each parameter of a path operation function, whe... |
| g10 | dependencies | tests | 1 | - | Which dependencies does the endpoint that opts out of caching declare, and do... |
| g26 | dependencies | tests | 1 | - | For a WebSocket route on an APIRouter that is included in the app with its ow... |
| g29 | multi_file | mixed | 3 | - | Why is a dependency used in several places of one request executed only once,... |

## Better rank in B (2)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g12 | dependencies | source | 2 | 1 | If an APIRouter is created with dependencies, included into an app with more ... |
| g30 | multi_file | mixed | 10 | 1 | How does a dependency that declares a SecurityScopes parameter receive the co... |

## Worse rank in B (7)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g03 | definition | source | 1 | 2 | Where is SecurityScopes defined and what attributes does an instance expose? |
| g06 | how_it_works | tests | 1 | 6 | For a dependency that uses yield, what does the scope argument of Depends cha... |
| g09 | flow | source | 2 | 7 | When I write @app.get("/items") above a function, what chain of calls registe... |
| g18 | definition | tests | 1 | 3 | Which dependency in the test suite reads a value stored on the application st... |
| g25 | dependencies | tests | 1 | 6 | Which dependencies does the user endpoint declare in the security override te... |
| g27 | dependencies | source | 2 | 6 | How are dependencies listed in a decorator's dependencies argument, which hav... |
| g28 | multi_file | source | 1 | 2 | When I call include_router on the FastAPI app with a dependencies list, where... |
