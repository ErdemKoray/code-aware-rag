# C#: the development set

Made by `python -m coderag.eval.aspnet`; the rule is in [eval/README.md](../../../eval/README.md).

## Endpoints

Goal: precision 95%, recall 90%.

| Repository | Precision | Recall | Method same | Path same | Handler same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| tempo | 73/73 (100%) | 73/73 (100%) | 73/73 (100%) | 73/73 (100%) | 73/73 (100%) | 0 | 0 | 0 |
| ecommerce | 14/14 (100%) | 14/14 (100%) | 14/14 (100%) | 14/14 (100%) | 14/14 (100%) | 0 | 0 | 0 |
| boilerplate | 18/18 (100%) | 18/18 (100%) | 18/18 (100%) | 18/18 (100%) | 18/18 (100%) | 0 | 0 | 0 |
| **All** | 105/105 (100%) | 105/105 (100%) | 105/105 (100%) | 105/105 (100%) | 105/105 (100%) | 0 | 0 | 0 |

## Registrations

Goal: precision 95%, recall 90%.

| Repository | Precision | Recall | Key same | Provider same | Lifetime same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| tempo | 56/56 (100%) | 56/56 (100%) | 56/56 (100%) | 56/56 (100%) | 56/56 (100%) | 0 | 0 | 0 |
| ecommerce | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 0 | 0 | 0 |
| boilerplate | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) | 0 | 0 | 0 |
| **All** | 72/72 (100%) | 72/72 (100%) | 72/72 (100%) | 72/72 (100%) | 72/72 (100%) | 0 | 0 | 0 |

Reasons of open records: `factory` 1.

## Data access

Goal: precision 90%, recall 80%.

| Repository | Precision | Recall | Operation same | Entity same | Collection same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| tempo | 142/142 (100%) | 142/142 (100%) | 142/142 (100%) | 142/142 (100%) | 142/142 (100%) | 0 | 0 | 0 |
| ecommerce | 15/15 (100%) | 15/15 (100%) | 15/15 (100%) | 15/15 (100%) | 15/15 (100%) | 0 | 0 | 0 |
| boilerplate | 15/15 (100%) | 15/15 (100%) | 15/15 (100%) | 15/15 (100%) | 15/15 (100%) | 0 | 0 | 0 |
| **All** | 172/172 (100%) | 172/172 (100%) | 172/172 (100%) | 172/172 (100%) | 172/172 (100%) | 0 | 0 | 0 |

Weighted by the size of the strata: precision 100%, recall 100%.

Reasons of open records: `type_parameter` 9.

## Calls of generic classes

| Repository | Precision | Recall | Operation same | Entity same | Collection same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| tempo | – | – | – | – | – | 0 | 0 | 0 |
| ecommerce | – | – | – | – | – | 0 | 0 | 0 |
| boilerplate | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 0 | 0 | 0 |
| **All** | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 13/13 (100%) | 0 | 0 | 0 |

## Declarations of sets

| Repository | Precision | Recall | Operation same | Entity same | Collection same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| tempo | 14/14 (100%) | 14/14 (100%) | 14/14 (100%) | 14/14 (100%) | 14/14 (100%) | 0 | 0 | 0 |
| ecommerce | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) | 0 | 0 | 0 |
| boilerplate | 5/5 (100%) | 5/5 (100%) | 5/5 (100%) | 5/5 (100%) | 5/5 (100%) | 0 | 0 | 0 |
| **All** | 22/22 (100%) | 22/22 (100%) | 22/22 (100%) | 22/22 (100%) | 22/22 (100%) | 0 | 0 | 0 |

## Without an answer

`save`: 54 of 54 labelled places were found; `sql`: 8 of 8 labelled places were found.
