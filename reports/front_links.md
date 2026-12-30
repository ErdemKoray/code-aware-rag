# Links of the front end in the context

Made by `python -m coderag.eval.front_links` from the records in `reports/eval/front_links/`. The rule and the meaning of the settings are in [eval/README.md](../eval/README.md); the 45 golden questions, arm `today`.

## The rule

| Condition | At least | `names` | `resolved` | `requests` |
|---|---:|---:|---:|---:|
| full chains | 10 | 10 | 10 | 11 |
| files | 169 | 169 | 169 | 172 |
| ui files | 90 | 90 | 91 | 93 |
| ui by lines | 80 | **75** | **74** | **75** |
| api files | 31 | 32 | 31 | 31 |
| service files | 33 | 34 | 34 | 34 |
| data files | 32 | 33 | 33 | 34 |

A number in bold misses its condition. The rule gives `CONTEXT_LINKS=names`.

## Required files by layer

| Repository | Links | Full chains | ui | api | service | data | All |
|---|---:|---:|---:|---:|---:|---:|---:|
| Tempo | `names` | 3/15 | 29/37 | 14/17 | 10/19 | 13/18 | 53/77 |
| Tempo | `resolved` | 3/15 | 30/37 | 14/17 | 10/19 | 13/18 | 54/77 |
| Tempo | `requests` | 3/15 | 31/37 | 14/17 | 10/19 | 13/18 | 55/77 |
| OpenStudy | `names` | 5/15 | 33/34 | 7/18 | 10/12 | 14/21 | 57/78 |
| OpenStudy | `resolved` | 5/15 | 33/34 | 7/18 | 10/12 | 14/21 | 57/78 |
| OpenStudy | `requests` | 5/15 | 34/34 | 7/18 | 10/12 | 14/21 | 58/78 |
| Bucketwise Planner | `names` | 2/15 | 28/30 | 11/18 | 14/17 | 6/18 | 59/83 |
| Bucketwise Planner | `resolved` | 2/15 | 28/30 | 10/18 | 14/17 | 6/18 | 58/83 |
| Bucketwise Planner | `requests` | 3/15 | 28/30 | 10/18 | 14/17 | 7/18 | 59/83 |
| **All** | `names` | 10/45 | 90/101 | 32/53 | 34/48 | 33/57 | 169/238 |
| **All** | `resolved` | 10/45 | 91/101 | 31/53 | 34/48 | 33/57 | 169/238 |
| **All** | `requests` | 11/45 | 93/101 | 31/53 | 34/48 | 34/57 | 172/238 |

## Required places by lines

| Repository | Links | Full chains | ui | api | service | data | All |
|---|---:|---:|---:|---:|---:|---:|---:|
| Tempo | `names` | 2/15 | 22/37 | 13/17 | 9/19 | 11/18 | 45/77 |
| Tempo | `resolved` | 2/15 | 22/37 | 13/17 | 9/19 | 11/18 | 45/77 |
| Tempo | `requests` | 2/15 | 22/37 | 13/17 | 9/19 | 11/18 | 45/77 |
| OpenStudy | `names` | 2/15 | 28/34 | 7/18 | 6/12 | 11/21 | 48/78 |
| OpenStudy | `resolved` | 2/15 | 28/34 | 7/18 | 6/12 | 11/21 | 48/78 |
| OpenStudy | `requests` | 2/15 | 29/34 | 7/18 | 6/12 | 11/21 | 49/78 |
| Bucketwise Planner | `names` | 2/15 | 25/30 | 11/18 | 13/17 | 6/18 | 55/83 |
| Bucketwise Planner | `resolved` | 2/15 | 24/30 | 10/18 | 13/17 | 6/18 | 53/83 |
| Bucketwise Planner | `requests` | 2/15 | 24/30 | 10/18 | 13/17 | 6/18 | 53/83 |
| **All** | `names` | 6/45 | 75/101 | 31/53 | 28/48 | 28/57 | 148/238 |
| **All** | `resolved` | 6/45 | 74/101 | 30/53 | 28/48 | 28/57 | 146/238 |
| **All** | `requests` | 6/45 | 75/101 | 30/53 | 28/48 | 28/57 | 147/238 |

## What changed against `names`

- `resolved`, files: 1 came (t14 `frontend/lib/queries.ts`); 1 went (b14 `backend/src/presentation/http/middleware/auth.middleware.ts`).
- `resolved`, places by lines: 1 came (t14 `frontend/lib/queries.ts`); 3 went (t14 `frontend/lib/api.ts`, b02 `frontend/src/api/client.ts`, b14 `backend/src/presentation/http/middleware/auth.middleware.ts`).
- `requests`, files: 4 came (t05 `frontend/lib/api.ts`, t14 `frontend/lib/queries.ts`, o09 `web/src/lib/queries.ts`, b07 `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts`); 1 went (b14 `backend/src/presentation/http/middleware/auth.middleware.ts`).
- `requests`, places by lines: 3 came (t14 `frontend/lib/queries.ts`, o01 `web/src/lib/queries.ts`, b07 `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts`); 4 went (t14 `frontend/lib/api.ts`, b02 `frontend/src/api/client.ts`, b11 `backend/src/infrastructure/persistence/postgres/postgres-skipped-debt-payment.repository.ts`, b14 `backend/src/presentation/http/middleware/auth.middleware.ts`).
