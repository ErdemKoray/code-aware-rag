## The development set

| Repository | Precision | Recall | Path right | Method right | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|
| tempo | 65/65 (100%) | 65/65 (100%) | 65/65 (100%) | 65/65 (100%) | 0 | 0 |
| openstudy | 60/61 (98%) | 60/61 (98%) | 60/61 (98%) | 61/61 (100%) | 0 | 0 |
| bucketwise | 32/32 (100%) | 32/32 (100%) | 32/32 (100%) | 32/32 (100%) | 0 | 0 |
| booklogr | 46/46 (100%) | 46/46 (100%) | 46/46 (100%) | 46/46 (100%) | 0 | 0 |
| **All** | 203/204 (100%) | 203/204 (100%) | 203/204 (100%) | 204/204 (100%) | 0 | 0 |

Labels without a path, and what was given for them: call: without a path 3, wrapper: without a path 9.

Errors: wrong path 1

| Repository | Place | Error | Label | Extracted |
|---|---:|---:|---:|---:|
| openstudy | `web/src/routes/landing.tsx:156` | wrong path | `GET /repos/{}` | `GET /repos/openstudy-dev/OpenStudy` |
