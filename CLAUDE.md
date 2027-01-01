# Code-Aware RAG

AST-based RAG over Python repositories. Target repo: pinned FastAPI under `data/repos/fastapi`.
Current sprint: **S32 — Cross-stack evaluation (M7)**. Sprint notes live in `notes/`.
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
- Commit each step after tests and ruff pass, and push it to the branch of the current sprint
  without asking (`git push -u origin sprint/sNN-name`), so the work survives a crash. Only that
  branch: never push to `main` and never force a push. Never merge and never tag unless asked.
- CI: after every push look at the result of **every** job, the Docker smoke test (`compose`) included:
  `uv run python scripts/ci_status.py --wait`. While a job is red, do not start a new step: find the cause and
  fix it first. An unknown result (the API limit of GitHub) is not a green one: wait and ask again.
- Permissions (`.claude/settings.json`): pushing a sprint branch, `docker compose` and
  `uv run python -m coderag` run without asking; removing a repository (`repo remove`), tags and
  merges ask; pushing to `main`, forced pushes and commands that delete Docker data (`down -v`,
  `volume rm`, `volume prune`, `system prune`) are forbidden, in any spelling. That a command runs
  without asking does not approve what it spends: the budget and indexing rules below still hold.
- Never create, edit or delete files outside the repository. The only exceptions are tool caches
  (uv, ruff, pytest) and pytest's temporary directories. Put temporary scripts and their output
  under `data/out/` (gitignored).
- In PowerShell, discard output with `| Out-Null` or `$null`.
  Never redirect to `/tmp`, `/dev/null` or any path outside the repository.
- Budget envelope: at the start of a sprint give, with the plan, a spending estimate (Claude API and
  Voyage, with a 25% margin). The amounts the owner approves are the hard limits of that sprint:
  within them do not ask again; if the estimate plus the margin of what is left to do would reach
  one, stop and ask before spending. Keep count and write the totals in the sprint notes.
- Indexing a whole repository again always needs its own estimate and the owner's approval.
  Never change the rate-limit settings.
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
- After each step: run only the tests of the modules that changed, on one Python version, then
  `uv run python -m ruff check .` and `uv run python -m ruff format --check .`. If all pass, commit
  with a Conventional Commit message, push and continue.
- The full test suite runs locally only once, at the end of the sprint, on both Python versions
  (3.12 and 3.14). CI runs the full suite on every push to a sprint branch. The limit of two test
  processes at a time stays.
- Parity comparison: in a sprint that does not change search, context or answer code, run it only
  once, at the end of the sprint, from the caches.
- Do not ask the owner questions. Take decisions consistently with earlier decisions and write each one,
  with its reason, in the sprint notes. Stop only if something would change the project's scope.
- Keep a running log in `notes/sprint-XX.md`: each step, its commit, and every decision with its reason.
  No "mastery questions" sections in the notes.
- Reply to the owner in Turkish. Code, identifiers, comments, CLI output and commit messages in English.