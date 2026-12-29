# Code-Aware RAG

AST-based RAG over Python repositories. Target repo: pinned FastAPI under `data/repos/fastapi`.
Current sprint: **S22 — containers and observability**. Sprint notes live in `notes/`.
Phase 3 (S22–S53) is planned in [docs/roadmap.md](docs/roadmap.md).

## Phase 3 principles
- No regression in the FastAPI and click golden results or in the held-out results.
- Every new feature is measured.
- A default changes only by a rule written beforehand and applied on the held-out set.
- Counts are logged, never content.

## Environment
- Windows, PowerShell. Give PowerShell commands, not bash.
- Python via uv. Add dependencies with `uv add` / `uv add --dev`. Never use pip.
- Windows App Control blocks the launcher .exe files in `.venv\Scripts`.
  Always run tools through Python:
  - Tests: `uv run python -m pytest`
  - Lint: `uv run python -m ruff check .`
  - Format: `uv run python -m ruff format .`
  - CLI: `uv run python -m coderag --help`
- Run the tests with at most two processes at a time (four at once coincided with a crash).
- Never try to work around the App Control policy in any other way.

## Hard rules
- Never modify anything under `data/repos/`. It is the pinned target repository; evaluation depends on it.
- Never read or print `.env`. Settings come from `coderag.config.Settings`.
- The held-out set (`eval/heldout.jsonl`, `eval/heldout_notes.jsonl`) is never used to choose a
  setting, a prompt or anything else: no sweeps, grids or debugging on it. It is used only for
  decisions fixed beforehand: write what is compared and which result leads to which decision, commit
  that, then measure and follow it. Tune on the golden set. Record every use in `eval/README.md`.
- You may commit after tests and ruff pass. Never push, tag or merge unless asked.
  Exception for sprint 22: after every commit push the sprint branch, without asking
  (`git push -u origin sprint/s22-containers`), so the work survives a crash. Only this branch:
  pushing to `main`, merging and tagging stay forbidden.
- Never create, edit or delete files outside the repository. The only exceptions are tool caches
  (uv, ruff, pytest) and pytest's temporary directories. Put temporary scripts and their output
  under `data/out/` (gitignored).
- In PowerShell, discard output with `| Out-Null` or `$null`.
  Never redirect to `/tmp`, `/dev/null` or any path outside the repository.
- Voyage budget: up to 100,000 tokens of Voyage requests per sprint in total (a few cents) need no
  question; keep count and write the total in the sprint notes. A full index run, or any job larger
  than that, needs the owner's approval first. Never change the rate-limit settings.
- Spending estimates (Claude API and Voyage) include a 25% margin. An approved amount is a hard
  ceiling: if the estimate plus the margin would reach it, stop and ask before spending.
- Small fixes that are local, free and consistent with earlier decisions (an inconsistency in notes,
  reports or texts, for example): do not ask. Do them and say so in the summary.

## Conventions
- Layout: `src/coderag/`, tests in `tests/`.
- Commits: Conventional Commits, e.g. `feat(scan): ...`.
  Scopes: scan, parsing, chunking, graph, embed, index, retrieve, generate, api, cli, config, eval.
- One branch per sprint (`sprint/sNN-name`), merged via PR, then tagged `sprint-NN`.
- Type hints everywhere. Every new behavior gets a test.

## Working mode
You write, test and commit; the owner reviews at the end of each sprint.
- At the start of a sprint, present the plan and the design decisions, then wait for the
  owner's approval.
- After approval, write all the code, including core logic.
- Work in small steps: one class, one function or one file per step.
- After each step: run `uv run python -m pytest`, `uv run python -m ruff check .` and
  `uv run python -m ruff format --check .`. If all pass, commit with a Conventional Commit
  message and continue.
- Do not ask the owner questions. Take decisions consistently with earlier decisions and write each one,
  with its reason, in the sprint notes. Stop only if something would change the project's scope.
- Keep a running log in `notes/sprint-XX.md`: each step, its commit, and every decision with its reason.
  No "mastery questions" sections in the notes.
- Reply to the owner in Turkish. Code, identifiers, comments, CLI output and commit messages in English.