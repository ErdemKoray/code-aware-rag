# The baseline of the cross-stack questions (sprint 27)

45 questions about user flows from the browser to the database, on three repositories. The measures are defined in [eval/README.md](../eval/README.md), committed before anything was measured. The settings are the defaults, no setting was chosen from these numbers, and the held-out questions were not measured. Made by `python -m coderag.eval.cross_stack_run report` from the records in [eval/cross_stack/](eval/cross_stack/).

## In short

- **In 10 of 45 questions (22%, 95% interval 13–36%) every required file reaches the context;** in 20 of 45
  (44%) every layer has at least one. Another 12 questions miss a single file. When a block must also overlap the
  expected lines, 6 questions (13%) keep their full chain.
- **The browser end is found, the server end is not.** `ui` 89% of the required files, `service` 71%, `api` 60%,
  `data` 58%. The likely reason: the words of the questions
  are the words of the pages, and routers and repositories share few of them.
- **Where the chain breaks depends on the repository.** OpenStudy: the thin routers (10 of 18 router places
  missed). Bucketwise Planner: the PostgreSQL repositories (11 of 17 missed; the transactions one alone in 6
  questions). Tempo: the places in endpoint files are found (23 of 24), the services behind them less often (9 of 19 missed).
- **The search alone gives 4 full chains, today's context 10.** The filling of the budget, and in OpenStudy
  the neighbours in the graph, add 41 of the 169 required files found.
- **Sections (YAML, JSON, SQL) change no chain.** Three required files, all migrations of OpenStudy, can be found
  only there, and the first five sections hold all three; but each of these questions misses other files too. On
  top they cost 1,100 tokens and lose nothing; inside the budget they gain 4 required files and lose 9.
- **Answers: correctness 3.68, groundedness 4.57.** Correctness hardly follows the chain (3.80 with the full chain, 3.58 when a layer is missing;
  10 and 25 questions, too few to call it a difference): it is judged on 3 to 5 key points, and the chain asks for
  every file. The two measure different things, and later sprints should report both.
- **Nothing is known from memory:** mean 1.02, no question at 3 or more. The repositories were a good choice.

The 16 invalid citations are in three answers about Bucketwise Planner, 13 of them in one (`b15`): the model
shortened long paths to the file name. The lines it names are not checked then.

**Limits.** Three repositories, all calling the server with `fetch`, 15 questions each: a repository's row moves by 7 points
with one question. Questions, audit and decisions come from separate sessions of one model
(`claude-sonnet-5-6`), and they differed on 24% of the files, so the list of required files is itself a judgement;
the measure is strict about it. Answers were written and judged by the same small model.

## The chain in today's context

*Full*: a block of every required file. *Connected*: in every layer at least one required file. *By lines*: only a block that overlaps the expected lines counts.

| Repository | **Full chain** | Connected chain | Full, by lines | Connected, by lines | Context tokens |
|---|---:|---:|---:|---:|---:|
| Tempo | 3/15 (20%) | 10/15 (67%) | 2/15 (13%) | 7/15 (47%) | 9185 |
| OpenStudy | 5/15 (33%) | 6/15 (40%) | 2/15 (13%) | 5/15 (33%) | 9218 |
| Bucketwise Planner | 2/15 (13%) | 4/15 (27%) | 2/15 (13%) | 4/15 (27%) | 8587 |
| **All** | 10/45 (22%) | 20/45 (44%) | 6/45 (13%) | 16/45 (36%) | 8997 |

## Required files by layer

| Repository | ui | api | service | data | All |
|---|---:|---:|---:|---:|---:|
| Tempo | 29/37 (78%), 8 missed | 14/17 (82%), 3 missed | 10/19 (53%), 9 missed | 13/18 (72%), 5 missed | 53/77 (69%), 24 missed |
| OpenStudy | 33/34 (97%), 1 missed | 7/18 (39%), 11 missed | 10/12 (83%), 2 missed | 14/21 (67%), 7 missed | 57/78 (73%), 21 missed |
| Bucketwise Planner | 28/30 (93%), 2 missed | 11/18 (61%), 7 missed | 14/17 (82%), 3 missed | 6/18 (33%), 12 missed | 59/83 (71%), 24 missed |
| **All** | 90/101 (89%), 11 missed | 32/53 (60%), 21 missed | 34/48 (71%), 14 missed | 33/57 (58%), 24 missed | 169/238 (71%), 69 missed |

By lines:

| Repository | ui | api | service | data | All |
|---|---:|---:|---:|---:|---:|
| Tempo | 22/37 (59%), 15 missed | 13/17 (76%), 4 missed | 9/19 (47%), 10 missed | 11/18 (61%), 7 missed | 45/77 (58%), 32 missed |
| OpenStudy | 28/34 (82%), 6 missed | 7/18 (39%), 11 missed | 6/12 (50%), 6 missed | 11/21 (52%), 10 missed | 48/78 (62%), 30 missed |
| Bucketwise Planner | 25/30 (83%), 5 missed | 11/18 (61%), 7 missed | 13/17 (76%), 4 missed | 6/18 (33%), 12 missed | 55/83 (66%), 28 missed |
| **All** | 75/101 (74%), 26 missed | 31/53 (58%), 22 missed | 28/48 (58%), 20 missed | 28/57 (49%), 29 missed | 148/238 (62%), 90 missed |

Helpful files, which no chain needs: 47/177 (27%) found.

## The search alone, and the sections of configuration and SQL

*first 10 results*: the search before the graph and the filling of the budget. The two arms with sections are measured only; the default is decided in sprint 32.

| Context | Full chain | Connected | Full, by lines | ui | api | service | data | All files | Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| first 10 results | 4/45 (9%) | 11/45 (24%) | 4/45 (9%) | 68/101 (67%) | 28/53 (53%) | 27/48 (56%) | 23/57 (40%) | 128/238 (54%) | 4303 |
| today | 10/45 (22%) | 20/45 (44%) | 6/45 (13%) | 90/101 (89%) | 32/53 (60%) | 34/48 (71%) | 33/57 (58%) | 169/238 (71%) | 8997 |
| sections on top | 10/45 (22%) | 20/45 (44%) | 6/45 (13%) | 90/101 (89%) | 32/53 (60%) | 34/48 (71%) | 36/57 (63%) | 172/238 (72%) | 10100 |
| sections in the budget | 10/45 (22%) | 20/45 (44%) | 6/45 (13%) | 85/101 (84%) | 31/53 (58%) | 33/48 (69%) | 35/57 (61%) | 164/238 (69%) | 8999 |

3 required files are in the sections collection only (SQL and the like), so today's context cannot hold them: o07 `migrations/20260925000001_courses_archived.sql`, o10 `migrations/00000000000000_baseline.sql`, o11 `migrations/20260516020007_events_trigger_user_id.sql`.

- *sections on top*: gains o07 `migrations/20260925000001_courses_archived.sql`, o10 `migrations/00000000000000_baseline.sql`, o11 `migrations/20260516020007_events_trigger_user_id.sql`; loses none.
- *sections in the budget*: gains o07 `migrations/20260925000001_courses_archived.sql`, o10 `migrations/00000000000000_baseline.sql`, o11 `migrations/20260516020007_events_trigger_user_id.sql`, b07 `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts`; loses t06 `frontend/lib/api.ts`, t08 `frontend/lib/api.ts`, t09 `frontend/lib/api.ts`, o04 `web/src/components/dashboard/task-inbox.tsx`, o05 `app/services/tasks.py`, o07 `app/services/courses.py`, o07 `app/services/dashboard.py`, b01 `frontend/src/api/client.ts`, b14 `backend/src/presentation/http/middleware/auth.middleware.ts`.

## By flow

| Flow | Questions | Full chain | Connected | Required files found |
|---|---:|---:|---:|---:|
| register | 3 | 2 | 3 | 16/18 (89%) |
| login | 3 | 1 | 3 | 16/19 (84%) |
| create | 7 | 1 | 2 | 21/34 (62%) |
| list | 6 | 1 | 2 | 21/29 (72%) |
| view | 7 | 1 | 1 | 19/36 (53%) |
| update | 9 | 1 | 4 | 37/50 (74%) |
| delete | 3 | 0 | 1 | 8/13 (62%) |
| other | 7 | 3 | 4 | 31/39 (79%) |

## Answers

Written and judged by `claude-haiku-5-5`, every answer judged 2 times; from memory: the same questions without a context, judged once. A good guess counts as memory, so that column is an upper bound.

| Questions | Count | Correctness | Groundedness | Citations | Not found | Invalid citations | Correctness from memory |
|---|---:|---:|---:|---:|---:|---:|---:|
| Tempo | 15 | 3.83 | 4.60 | 4.07 | 0 | 0 | 1.07 |
| OpenStudy | 15 | 3.77 | 4.50 | 4.03 | 1 | 0 | 1.00 |
| Bucketwise Planner | 15 | 3.43 | 4.60 | 4.10 | 0 | 16 | 1.00 |
| **All** | 45 | 3.68 | 4.57 | 4.07 | 1 | 16 | 1.02 |
| full chain in the context | 10 | 3.80 | 4.45 | 4.20 | 0 | 0 | 1.00 |
| connected, not full | 10 | 3.80 | 4.60 | 4.15 | 0 | 0 | 1.00 |
| not connected | 25 | 3.58 | 4.60 | 3.98 | 1 | 16 | 1.04 |
| without the possibly known | 45 | 3.68 | 4.57 | 4.07 | 1 | 16 | 1.02 |

Of the answers at 3 or lower at the first scoring, 6 had less than half of the key points' code in their context (search) and 15 had it (generation).

Possibly known (0 of 45): none.

## Every question

| Id | Flow | Files | Full | Connected | Correctness | Missing |
|---|---|---:|---:|---:|---:|---|
| t01 | register | 5/7 | no | yes | 3.0 | service: `api/Services/PasswordService.cs`<br>service: `api/Services/JwtService.cs` |
| t02 | login | 5/7 | no | yes | 5.0 | service: `api/Services/PasswordService.cs`<br>api: `api/Authentication/TempoJwtBearerEvents.cs` |
| t03 | create | 2/5 | no | no | 4.0 | ui: `frontend/components/FileUpload.tsx`<br>ui: `frontend/lib/api.ts`<br>data: `api/Services/WorkoutQueryService.cs` |
| t04 | list | 4/4 | yes | yes | 2.0 | – |
| t05 | delete | 2/4 | no | yes | 4.0 | ui: `frontend/lib/api.ts`<br>data: `api/Data/TempoDbContext.cs` |
| t06 | create | 2/4 | no | yes | 2.0 | ui: `frontend/components/ShoeManagementSection.tsx`<br>data: `api/Models/Shoe.cs` |
| t07 | list | 3/4 | no | yes | 4.0 | ui: `frontend/components/ShoeManagementSection.tsx` |
| t08 | other | 4/7 | no | yes | 3.5 | api: `api/Authentication/TempoJwtBearerEvents.cs`<br>service: `api/Services/PasswordPolicy.cs`<br>service: `api/Services/JwtService.cs` |
| t09 | update | 5/7 | no | yes | 4.5 | service: `api/Services/TrackPointRehydration.cs`<br>service: `api/Services/TrackGeometry.cs` |
| t10 | other | 4/5 | no | no | 4.0 | service: `api/Services/RelativeEffortService.cs`<br>data: `api/Services/RelativeEffortService.cs` |
| t11 | update | 4/4 | yes | yes | 5.0 | – |
| t12 | view | 4/4 | yes | yes | 3.0 | – |
| t13 | view | 1/4 | no | no | 4.0 | ui: `frontend/components/BestEffortsChart.tsx`<br>ui: `frontend/lib/api.ts`<br>api: `api/Endpoints/StatsEndpoints.cs` |
| t14 | view | 3/5 | no | no | 5.0 | ui: `frontend/lib/queries.ts`<br>service: `api/Utils/LocalCalendar.cs` |
| t15 | view | 5/6 | no | no | 4.5 | data: `api/Services/BestEffortService.cs` |
| o01 | register | 5/5 | yes | yes | 5.0 | – |
| o02 | login | 5/5 | yes | yes | 3.0 | – |
| o03 | create | 4/4 | yes | yes | 5.0 | – |
| o04 | list | 3/5 | no | no | 3.0 | api: `app/routers/tasks.py`<br>data: `app/services/tasks.py` |
| o05 | create | 3/4 | no | no | 4.0 | api: `app/routers/tasks.py` |
| o06 | update | 3/4 | no | no | 3.0 | api: `app/routers/tasks.py` |
| o07 | update | 5/9 | no | no | 3.0 | api: `app/routers/courses.py`<br>api: `app/routers/dashboard.py`<br>api: `app/schemas.py`<br>data: `migrations/20260925000001_courses_archived.sql` |
| o08 | create | 3/5 | no | no | 2.0 | api: `app/routers/slots.py`<br>data: `app/services/slots.py` |
| o09 | view | 2/7 | no | no | 3.0 | ui: `web/src/lib/queries.ts`<br>api: `app/routers/dashboard.py`<br>service: `app/services/dashboard.py`<br>data: `app/services/study_topics.py`<br>data: `app/services/slots.py` |
| o10 | delete | 3/5 | no | no | 2.0 | api: `app/routers/lectures.py`<br>data: `migrations/00000000000000_baseline.sql` |
| o11 | list | 4/6 | no | no | 5.0 | api: `app/routers/events.py`<br>data: `migrations/20260516020007_events_trigger_user_id.sql` |
| o12 | other | 4/4 | yes | yes | 4.0 | – |
| o13 | other | 4/4 | yes | yes | 5.0 | – |
| o14 | update | 5/6 | no | no | 5.0 | api: `app/routers/settings.py` |
| o15 | update | 4/5 | no | yes | 4.5 | service: `app/services/secrets.py` |
| b01 | register | 6/6 | yes | yes | 3.0 | – |
| b02 | login | 6/7 | no | yes | 3.5 | ui: `frontend/src/components/ProtectedRoute.tsx` |
| b03 | create | 3/6 | no | no | 3.5 | api: `backend/src/presentation/http/controllers/transaction.controller.ts`<br>data: `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts`<br>data: `backend/src/infrastructure/persistence/postgres/postgres-debt.repository.ts` |
| b04 | list | 5/6 | no | no | 3.0 | data: `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts` |
| b05 | view | 2/5 | no | no | 2.0 | api: `backend/src/presentation/http/controllers/fortnight.controller.ts`<br>data: `backend/src/infrastructure/persistence/postgres/postgres-fortnight-snapshot.repository.ts`<br>data: `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts` |
| b06 | update | 5/6 | no | yes | 4.0 | api: `backend/src/presentation/http/routes/transaction.routes.ts` |
| b07 | delete | 3/4 | no | no | 4.5 | data: `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts` |
| b08 | create | 4/6 | no | no | 3.0 | api: `backend/src/presentation/http/controllers/debt.controller.ts`<br>data: `backend/src/infrastructure/persistence/postgres/postgres-debt.repository.ts` |
| b09 | list | 2/4 | no | no | 3.0 | api: `backend/src/presentation/http/controllers/debt.controller.ts`<br>service: `backend/src/application/use-cases/list-debts.use-case.ts` |
| b10 | update | 3/4 | no | no | 5.0 | api: `backend/src/presentation/http/controllers/debt.controller.ts` |
| b11 | other | 6/6 | yes | yes | 3.0 | – |
| b12 | view | 2/5 | no | no | 3.0 | api: `backend/src/presentation/http/controllers/dashboard.controller.ts`<br>data: `backend/src/infrastructure/persistence/postgres/postgres-debt.repository.ts`<br>data: `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts` |
| b13 | update | 3/5 | no | no | 4.0 | data: `backend/src/infrastructure/persistence/postgres/postgres-user.repository.ts`<br>ui: `frontend/src/contexts/AuthProvider.tsx` |
| b14 | other | 6/8 | no | no | 4.0 | data: `backend/src/infrastructure/auth/TokenBlacklist.ts`<br>service: `backend/src/application/use-cases/refresh-token.use-case.ts` |
| b15 | other | 3/5 | no | no | 3.0 | service: `backend/src/application/use-cases/record-transaction.use-case.ts`<br>data: `backend/src/infrastructure/persistence/postgres/postgres-transaction.repository.ts` |
