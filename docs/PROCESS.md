# Process

`uv sync` and `npm install` at the repo root install everything, including a git pre-commit hook. `npm run dev` starts the backend, dashboard and agent service. Its Python processes explicitly receive the root `.env` file when present.

`npm run check` runs every check:

- Python: ruff (lint and format), pyright, and pytest with 80% coverage
- TypeScript: ESLint, Prettier, tsc, and vitest with 80% coverage
- Playwright end-to-end tests

The pre-commit hook runs the format, lint, type and unit test checks on every commit.

## Planning

When asked to plan, as in "Please plan the pilot", write the plan to `docs/PLAN.md` and write no code.

- Split the work into phases, usually 5 or 6, each building on the last.
- Give each phase detailed success criteria that you can verify yourself: tests that pass, commands and their output, API calls and their responses, and pages you check in the browser with the Playwright MCP server. Write each one as a checkbox.
- Then stop and wait until you are asked to implement the plan.

## Implementing

When asked to implement the plan, as in "Please implement the plan for the pilot", build every phase in order without stopping. For each phase:

1. Build it, with tests.
2. Check every success criterion and fix whatever fails.
3. Tick off its criteria in the approved plan (for durable state, `docs/PLAN_DURABLE.md`) and update `docs/STATUS.md`.
4. Commit. The pre-commit hook runs the checks; if it fails, fix the problem and commit again.

When the last phase is done, run `npm run check` and report the results.

## Rules

- Add tests with each change. Tests never call a model; use a stub model.
- Outside a plan, commit each change once you have checked it.
- Run `npm run check` before you hand work over.
- Never use `git commit --no-verify`.
- Never lower a threshold, turn off a rule or exclude a file to get a green run. If a rule looks wrong, stop and ask.
- Keep `docs/STATUS.md` up to date.
- Never push.
- Don't open `data/evals/` unless you're asked to.
- Everything must work on Windows: write `package.json` scripts as `uv run` commands or `.mjs` files.

## Swarm and evaluation checks

Run `npm run check` with the development `.env` set aside and provider variables unset. Python exercises concurrency, recovery and evaluation scoring against private SQLite files with stub models. Playwright starts a separate dashboard on 5174, backend on 8010 and agent receiver on 8003. The receiver records dispatch and evaluation starts and reads the saved sign-off when notified. Restore the development environment after the check.

For real-model acceptance, run `npm run seed` once, start `npm run dev`, and start a dispatch at N=3 from the queue page. Stop it partway by killing every process listening on port 8002, then restart `npm run dev` and start a dispatch at N=25. Compare the runs' claim start times and confirm claims left in progress keep their thread and attempt. The N=25 run should take well under the sum of its claims' times. Sign off a held claim and check the paid amount, handler and time within five seconds. During the runs, sample `SELECT count(*) FROM pg_stat_activity WHERE usename = 'postgres'` through the read-only Supabase connector; keep it at 12 or below.

Run a whole-set evaluation at N=25 and the held-out `tiny` set at N=5 from the Scoreboard. Check every measure, confirm the queue counts are unchanged, and open an evaluation claim to confirm it has no sign-off form. Find the N=25 dispatch's claims together through their Langfuse run tag. Prefer GPT-6 Luna; if OpenRouter returns HTTP 402, repeat through the OpenRouter Free selector and record that deviation.
