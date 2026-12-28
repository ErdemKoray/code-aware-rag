# Context evaluation: the first search results with and without the graph

30 golden questions. The context of a question is made of its first 10 hybrid search results and, for each, up to 2 chunks the symbol graph adds, packed into 8000 tokens (`rag context`). *Recall* is the mean share of the expected files that have a block in the context, *Hit* the questions with at least one, *Gained* the expected files only the graph brought, *Noise* the tokens the graph added in files that are not expected, as a share of the context. Without the graph the context is the same search results alone, so its recall is the recall@10 of the search when they all fit.

## Summary

| Context | Recall | Hit | Tokens (mean) | Tokens (max) | Blocks | Noise | Gained |
|---|---:|---:|---:|---:|---:|---:|---:|
| without the graph | 0.778 | 28/30 | 3176 | 5851 | 9.8 | 0.0% | 0 |
| with the graph | 0.886 | 29/30 | 4830 | 8000 | 16.3 | 21.5% | 9 |

Target: context recall >= 80%. With the graph: 88.6% (met); without: 77.8%.

### By question type

| Group | Questions | Recall | Hit | Tokens (mean) | Noise |
|---|---:|---:|---:|---:|---:|
| definition | 6 | 1.000 -> 1.000 | 6 -> 6 | 2906 -> 4630 | 36.8% |
| how_it_works | 6 | 0.833 -> 1.000 | 6 -> 6 | 2624 -> 3622 | 14.8% |
| flow | 6 | 0.472 -> 0.569 | 5 -> 5 | 3714 -> 5680 | 16.7% |
| dependencies | 6 | 0.917 -> 1.000 | 6 -> 6 | 2884 -> 5022 | 30.0% |
| multi_file | 6 | 0.667 -> 0.861 | 5 -> 6 | 3755 -> 5196 | 9.8% |

### By where the answer is

| Group | Questions | Recall | Hit | Tokens (mean) | Noise |
|---|---:|---:|---:|---:|---:|
| source | 19 | 0.702 -> 0.846 | 17 -> 18 | 3408 -> 5291 | 21.3% |
| tests | 8 | 0.969 -> 0.969 | 8 -> 8 | 2512 -> 3603 | 26.8% |
| mixed | 3 | 0.750 -> 0.917 | 3 -> 3 | 3481 -> 5182 | 13.0% |

### By half of the golden set

`g01`-`g15` are the questions of the first baselines, `g16`-`g30` were written later; a setting that helps both is less likely to be a trick of these questions.

| Group | Questions | Recall | Hit | Tokens (mean) | Noise |
|---|---:|---:|---:|---:|---:|
| g01-g15 | 15 | 0.789 -> 0.889 | 14 -> 15 | 3233 -> 5089 | 22.6% |
| g16-g30 | 15 | 0.767 -> 0.883 | 14 -> 14 | 3120 -> 4571 | 20.3% |

## Chunks added per result and the budget (10 results)

Each cell: context recall / mean tokens / noise share.

| Chunks added per result | 4000 tokens | 8000 tokens | 16000 tokens |
|---|---:|---:|---:|
| 0 | 0.778 / 2901 / 0% | 0.778 / 3176 / 0% | 0.778 / 3176 / 0% |
| 1 | 0.864 / 3356 / 8% | 0.875 / 4043 / 13% | 0.875 / 4043 / 13% |
| 2 | 0.875 / 3556 / 12% | 0.886 / 4830 / 22% | 0.886 / 4977 / 22% |
| 3 | 0.867 / 3615 / 14% | 0.886 / 5110 / 24% | 0.886 / 5432 / 26% |
| 4 | 0.867 / 3680 / 15% | 0.875 / 5330 / 27% | 0.886 / 5798 / 29% |
| 6 | 0.867 / 3713 / 16% | 0.875 / 5608 / 30% | 0.897 / 6370 / 33% |
| 8 | 0.867 / 3700 / 15% | 0.875 / 5830 / 32% | 0.897 / 6716 / 36% |

## Results put in the context (2 added per result, 8000 tokens)

Each cell: context recall / mean tokens.

| Results | Without the graph | With the graph |
|---|---:|---:|
| 3 | 0.703 / 917 | 0.828 / 1688 |
| 5 | 0.744 / 1592 | 0.844 / 2793 |
| 10 | 0.778 / 3176 | 0.886 / 4830 |
| 15 | 0.786 / 4762 | 0.894 / 6280 |
| 20 | 0.811 / 6166 | 0.892 / 7194 |

## Which relations the graph is asked for

| Relations | Recall | Hit | Tokens (mean) | Noise | Gained |
|---|---:|---:|---:|---:|---:|
| all | 0.886 | 29/30 | 4830 | 21.5% | 9 |
| only class | 0.778 | 28/30 | 3431 | 2.4% | 0 |
| only dependency | 0.778 | 28/30 | 3223 | 0.4% | 0 |
| only callee | 0.861 | 29/30 | 4141 | 13.8% | 7 |
| only caller | 0.803 | 28/30 | 4188 | 16.7% | 2 |
| all but class | 0.886 | 29/30 | 4789 | 21.3% | 9 |
| all but dependency | 0.886 | 29/30 | 4784 | 21.5% | 9 |
| all but callee | 0.803 | 28/30 | 4449 | 17.5% | 2 |
| all but caller | 0.861 | 29/30 | 4263 | 14.4% | 7 |

## Questions where the graph brought expected files (7)

| Id | Type | Recall | Files only the graph brought | Question |
|---|---|---:|---|---|
| g04 | how_it_works | 0.50 -> 1.00 | fastapi/security/utils.py | How does OAuth2PasswordBearer pull the token out of a request, and ... |
| g09 | flow | 0.33 -> 0.67 | fastapi/applications.py | When I write @app.get("/items") above a function, what chain of cal... |
| g14 | multi_file | 0.00 -> 0.67 | fastapi/applications.py, fastapi/routing.py | When a test sets app.dependency_overrides[original] = replacement, ... |
| g20 | how_it_works | 0.50 -> 1.00 | fastapi/security/utils.py | How does HTTPBasic turn the Authorization header into a username an... |
| g24 | flow | 0.25 -> 0.50 | fastapi/dependencies/models.py | What happens to a plain synchronous generator dependency that uses ... |
| g27 | dependencies | 0.50 -> 1.00 | fastapi/routing.py | How are dependencies listed in a decorator's dependencies argument,... |
| g30 | multi_file | 0.25 -> 0.75 | fastapi/dependencies/models.py, fastapi/dependencies/utils.py | How does a dependency that declares a SecurityScopes parameter rece... |

## Questions where the graph lost expected files (0)

None: no question lost a file to the graph (or to the budget it fills).

## Questions where the graph added noise and brought nothing (23)

Blocks added in files that are not expected, in questions where the graph brought no expected file. The ten with the most noise tokens.

| Id | Type | Noise tokens | Share of context | Added blocks |
|---|---|---:|---:|---:|
| g01 | definition | 4098 | 52% | 11 |
| g02 | definition | 2499 | 46% | 5 |
| g26 | dependencies | 2268 | 42% | 9 |
| g05 | how_it_works | 1583 | 21% | 11 |
| g10 | dependencies | 1547 | 33% | 8 |
| g16 | definition | 1415 | 30% | 6 |
| g29 | multi_file | 1282 | 19% | 14 |
| g12 | dependencies | 1200 | 15% | 9 |
| g22 | flow | 1057 | 14% | 7 |
| g07 | flow | 1029 | 18% | 7 |

## Expected files still missing from the context (8 questions)

Where each missing file ranks in the first 50 hybrid results of its question ('-' when it is not among them).

| Id | Type | Recall | Missing file | Rank in the search |
|---|---|---:|---|---:|
| g07 | flow | 0.50 | fastapi/dependencies/utils.py | - |
| g08 | flow | 0.75 | fastapi/exceptions.py | - |
| g09 | flow | 0.67 | fastapi/dependencies/utils.py | - |
| g13 | multi_file | 0.75 | tests/test_modules_same_name_body/app/main.py | 13 |
| g14 | multi_file | 0.67 | fastapi/dependencies/utils.py | 34 |
| g23 | flow | 0.00 | fastapi/openapi/utils.py | - |
| g23 | flow | 0.00 | fastapi/dependencies/models.py | - |
| g24 | flow | 0.50 | fastapi/dependencies/utils.py | - |
| g24 | flow | 0.50 | fastapi/concurrency.py | - |
| g30 | multi_file | 0.75 | tests/test_security_scopes_sub_dependency.py | 19 |
