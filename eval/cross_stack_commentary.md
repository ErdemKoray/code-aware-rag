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
