# Calls, endpoints, SQL and links: the development set

Made by `python -m coderag.eval.links`; what is labelled and how it is compared is in [eval/README.md](../../../eval/README.md). The extractors were written with these labels in sight: the numbers say that nothing is broken, not how good they are.

Extractors and linker as of `f1cadc9`.

## Endpoints of FastAPI with their whole path

Goal: precision 95%, recall 90%. Reached: 100.0% and 100.0%.

| Repository | Precision | Recall | Method same | Path same | Handler same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| openstudy | 75/75 (100%) | 75/75 (100%) | 75/75 (100%) | 75/75 (100%) | 75/75 (100%) | 0 | 0 | 0 |
| **All** | 75/75 (100%) | 75/75 (100%) | 75/75 (100%) | 75/75 (100%) | 75/75 (100%) | 0 | 0 | 0 |

## SQL

Goal: precision 90%, recall 80%. Reached: 100.0% and 97.4%.

| Repository | Precision | Recall | Operation same | Table same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|
| openstudy | 47/47 (100%) | 47/50 (94%) | 47/47 (100%) | 47/47 (100%) | 0 | 0 | 3 |
| bucketwise | 66/66 (100%) | 66/66 (100%) | 66/66 (100%) | 66/66 (100%) | 0 | 0 | 0 |
| **All** | 113/113 (100%) | 113/116 (97%) | 113/113 (100%) | 113/113 (100%) | 0 | 0 | 3 |

Weighted by the size of the strata: precision 100.0%, recall 97.0%.

Errors: dropped 3.

| Repository | Place | Error | Label | Record | Reason |
|---|---:|---:|---:|---:|---:|
| openstudy | `scripts/seed_operator_password.py:49` | dropped | `read · users · –` | – |  |
| openstudy | `scripts/seed_operator_password.py:56` | dropped | `write · users · –` | – |  |
| openstudy | `scripts/seed_operator_password.py:89` | dropped | `write · users · –` | – |  |
