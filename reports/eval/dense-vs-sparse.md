# Evaluation comparison

**A**: `20261225-170511-dense-b110816` (dense, code b110816, 2026-12-25T17:05:11+00:00)

**B**: `20261225-170507-sparse-b110816` (sparse, code b110816, 2026-12-25T17:05:07+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 24/30 (80%) | 18/30 (60%) | -6 |
| Hit@10 | 26/30 (87%) | 22/30 (73%) | -4 |
| Recall@5 | 0.644 | 0.442 | -0.202 |
| Recall@10 | 0.736 | 0.569 | -0.167 |
| MRR | 0.766 | 0.516 | -0.250 |
| Place hit@10 | 24/30 (80%) | 16/30 (53%) | -8 |

Won 2, lost 6; of those found by both, better rank 3, worse rank 7, same rank or missed by both 12.

Found by both: 20. Only by A: 6. Only by B: 2. By neither: 2. By at least one: 28 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 6 -> 4 | 1.000 -> 0.667 | 0.861 -> 0.472 |
| how_it_works | 6 | 6 -> 5 | 0.833 -> 0.667 | 1.000 -> 0.694 |
| flow | 6 | 3 -> 5 | 0.306 -> 0.431 | 0.500 -> 0.440 |
| dependencies | 6 | 6 -> 4 | 1.000 -> 0.583 | 0.852 -> 0.389 |
| multi_file | 6 | 5 -> 4 | 0.542 -> 0.500 | 0.617 -> 0.583 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 15 -> 14 | 0.675 -> 0.531 | 0.699 -> 0.516 |
| tests | 8 | 8 -> 6 | 1.000 -> 0.719 | 1.000 -> 0.458 |
| mixed | 3 | 3 -> 2 | 0.417 -> 0.417 | 0.567 -> 0.667 |

## Questions won (2)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g08 | flow | source | - | 1 | What is the path from a request failing parameter validation to the client re... |
| g24 | flow | source | - | 4 | What happens to a plain synchronous generator dependency that uses yield, fro... |

## Questions lost (6)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g01 | definition | source | 1 | - | Where is the container class defined that records everything FastAPI learns a... |
| g02 | definition | source | 1 | - | Which helper decides whether a response with a given status code is allowed t... |
| g05 | how_it_works | source | 1 | - | How does FastAPI decide, for each parameter of a path operation function, whe... |
| g10 | dependencies | tests | 1 | - | Which dependencies does the endpoint that opts out of caching declare, and do... |
| g26 | dependencies | tests | 1 | - | For a WebSocket route on an APIRouter that is included in the app with its ow... |
| g29 | multi_file | mixed | 2 | - | Why is a dependency used in several places of one request executed only once,... |

## Better rank in B (3)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g03 | definition | source | 6 | 2 | Where is SecurityScopes defined and what attributes does an instance expose? |
| g12 | dependencies | source | 9 | 1 | If an APIRouter is created with dependencies, included into an app with more ... |
| g30 | multi_file | mixed | 5 | 1 | How does a dependency that declares a SecurityScopes parameter receive the co... |

## Worse rank in B (7)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g06 | how_it_works | tests | 1 | 6 | For a dependency that uses yield, what does the scope argument of Depends cha... |
| g07 | flow | source | 1 | 4 | Walk through what happens inside a path operation from the moment a JSON POST... |
| g09 | flow | source | 1 | 7 | When I write @app.get("/items") above a function, what chain of calls registe... |
| g18 | definition | tests | 1 | 3 | Which dependency in the test suite reads a value stored on the application st... |
| g25 | dependencies | tests | 1 | 6 | Which dependencies does the user endpoint declare in the security override te... |
| g27 | dependencies | source | 1 | 6 | How are dependencies listed in a decorator's dependencies argument, which hav... |
| g28 | multi_file | source | 1 | 2 | When I call include_router on the FastAPI app with a dependencies list, where... |
