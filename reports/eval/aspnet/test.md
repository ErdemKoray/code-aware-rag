# C#: the test set

Made by `python -m coderag.eval.aspnet`; the rule is in [eval/README.md](../../../eval/README.md).

## Endpoints

Goal: precision 95%, recall 90%.

| Repository | Precision | Recall | Method same | Path same | Handler same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| worxforge | 57/57 (100%) | 57/57 (100%) | 57/57 (100%) | 57/57 (100%) | 57/57 (100%) | 0 | 0 | 0 |
| rescuelink | 28/28 (100%) | 28/28 (100%) | 28/28 (100%) | 28/28 (100%) | 28/28 (100%) | 0 | 0 | 0 |
| university | 102/102 (100%) | 102/102 (100%) | 102/102 (100%) | 102/102 (100%) | 102/102 (100%) | 0 | 0 | 0 |
| **All** | 187/187 (100%) | 187/187 (100%) | 187/187 (100%) | 187/187 (100%) | 187/187 (100%) | 0 | 0 | 0 |

## Registrations

Goal: precision 95%, recall 90%.

| Repository | Precision | Recall | Key same | Provider same | Lifetime same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| worxforge | 28/28 (100%) | 28/28 (100%) | 28/28 (100%) | 28/28 (100%) | 28/28 (100%) | 0 | 0 | 0 |
| rescuelink | 23/23 (100%) | 23/23 (100%) | 23/23 (100%) | 23/23 (100%) | 23/23 (100%) | 0 | 0 | 0 |
| university | 70/70 (100%) | 70/70 (100%) | 70/70 (100%) | 70/70 (100%) | 70/70 (100%) | 0 | 0 | 0 |
| **All** | 121/121 (100%) | 121/121 (100%) | 121/121 (100%) | 121/121 (100%) | 121/121 (100%) | 0 | 0 | 0 |

Labels without an answer, and what was given for them: scan: without an answer 1.

Reasons of open records: `scan` 1, `factory` 1.

## Data access

Goal: precision 90%, recall 80%.

| Repository | Precision | Recall | Operation same | Entity same | Collection same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| worxforge | 111/111 (100%) | 111/111 (100%) | 111/111 (100%) | 111/111 (100%) | 111/111 (100%) | 0 | 0 | 0 |
| rescuelink | 24/24 (100%) | 24/24 (100%) | 24/24 (100%) | 24/24 (100%) | 24/24 (100%) | 0 | 0 | 0 |
| university | 31/31 (100%) | 31/31 (100%) | 31/31 (100%) | 31/31 (100%) | 31/31 (100%) | 0 | 0 | 0 |
| **All** | 166/166 (100%) | 166/166 (100%) | 166/166 (100%) | 166/166 (100%) | 166/166 (100%) | 0 | 0 | 0 |

Weighted by the size of the strata: precision 100%, recall 100%.

Reasons of open records: `type_parameter` 7.

## Calls of generic classes

| Repository | Precision | Recall | Operation same | Entity same | Collection same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| worxforge | – | – | – | – | – | 0 | 0 | 0 |
| rescuelink | – | – | – | – | – | 0 | 0 | 0 |
| university | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) | 0 | 0 | 0 |
| **All** | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) | 0 | 0 | 0 |

## Declarations of sets

| Repository | Precision | Recall | Operation same | Entity same | Collection same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| worxforge | – | – | – | – | – | 0 | 0 | 0 |
| rescuelink | – | – | – | – | – | 0 | 0 | 0 |
| university | 37/37 (100%) | 37/37 (100%) | 37/37 (100%) | 37/37 (100%) | 37/37 (100%) | 0 | 0 | 0 |
| **All** | 37/37 (100%) | 37/37 (100%) | 37/37 (100%) | 37/37 (100%) | 37/37 (100%) | 0 | 0 | 0 |

## Without an answer

`save`: 56 of 56 labelled places were found; `sql`: 9 of 9 labelled places were found.
