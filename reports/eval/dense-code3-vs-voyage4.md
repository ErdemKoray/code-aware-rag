# Evaluation comparison

**A**: `20261227-225614-dense-0e5c38d` (dense, code 0e5c38d, 2026-12-27T22:56:14+00:00)

**B**: `20261227-225558-dense-0e5c38d` (dense, code 0e5c38d, 2026-12-27T22:55:58+00:00)

30 questions asked by both. Won: a chunk of an expected file is in the top 10 of B and not of A. Lost: the other way round.

## Summary

| Measure | A | B | B - A |
|---|---:|---:|---:|
| Hit@5 | 24/30 (80%) | 25/30 (83%) | +1 |
| Hit@10 | 26/30 (87%) | 26/30 (87%) | +0 |
| Recall@5 | 0.644 | 0.669 | +0.025 |
| Recall@10 | 0.736 | 0.728 | -0.008 |
| MRR | 0.766 | 0.764 | -0.002 |
| Place hit@10 | 24/30 (80%) | 23/30 (77%) | -1 |

Won 1, lost 1; of those found by both, better rank 2, worse rank 4, same rank or missed by both 22.

Found by both: 25. Only by A: 1. Only by B: 1. By neither: 3. By at least one: 27 of 30.

### By question type

| Type | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| definition | 6 | 6 -> 6 | 1.000 -> 1.000 | 0.861 -> 1.000 |
| how_it_works | 6 | 6 -> 6 | 0.833 -> 0.833 | 1.000 -> 1.000 |
| flow | 6 | 3 -> 3 | 0.306 -> 0.264 | 0.500 -> 0.417 |
| dependencies | 6 | 6 -> 6 | 1.000 -> 0.917 | 0.852 -> 0.833 |
| multi_file | 6 | 5 -> 5 | 0.542 -> 0.625 | 0.617 -> 0.572 |

### By where the answer is

| Answer in | Questions | Hit@10 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| source | 19 | 15 -> 15 | 0.675 -> 0.636 | 0.699 -> 0.711 |
| tests | 8 | 8 -> 8 | 1.000 -> 1.000 | 1.000 -> 1.000 |
| mixed | 3 | 3 -> 3 | 0.417 -> 0.583 | 0.567 -> 0.478 |

## Questions won (1)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g08 | flow | source | - | 1 | What is the path from a request failing parameter validation to the client re... |

## Questions lost (1)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g07 | flow | source | 1 | - | Walk through what happens inside a path operation from the moment a JSON POST... |

## Better rank in B (2)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g03 | definition | source | 6 | 1 | Where is SecurityScopes defined and what attributes does an instance expose? |
| g12 | dependencies | source | 9 | 2 | If an APIRouter is created with dependencies, included into an app with more ... |

## Worse rank in B (4)

| Id | Type | Answer in | Rank in A | Rank in B | Question |
|---|---|---|---:|---:|---|
| g09 | flow | source | 1 | 2 | When I write @app.get("/items") above a function, what chain of calls registe... |
| g27 | dependencies | source | 1 | 2 | How are dependencies listed in a decorator's dependencies argument, which hav... |
| g29 | multi_file | mixed | 2 | 3 | Why is a dependency used in several places of one request executed only once,... |
| g30 | multi_file | mixed | 5 | 10 | How does a dependency that declares a SecurityScopes parameter receive the co... |
