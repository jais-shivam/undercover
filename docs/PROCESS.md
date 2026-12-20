# Process

`uv sync` and `npm install` at the repo root install everything, including a git pre-commit hook. `npm run dev` starts the backend, dashboard and agent service. Its Python processes explicitly receive the root `.env` file when present. `npm run build` builds the dashboard into `dashboard/dist`, with `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` from the root `.env` when present and otherwise from the process environment.

`npm run check` runs every check. Run it with the root `.env` set aside and provider, auth and judge variables unset. Checks and tests never read `.env`; only the production dashboard build (`npm run build`) reads it when present.

- Python: ruff (lint and format), pyright, and pytest with 80% coverage
- TypeScript: ESLint, Prettier, tsc, and vitest with 80% coverage
- Server group: `npm run check:server` imports `backend.main` in an isolated environment with only the `server` dependency group, without touching the project `.venv` or reading `.env`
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

- Add tests with each change. Tests never call a model, the judge, Supabase Auth or AWS, and never read `.env`; use stubs for each path.
- Outside a plan, commit each change once you have checked it.
- Run `npm run check` before you hand work over.
- Never use `git commit --no-verify`.
- Never lower a threshold, turn off a rule or exclude a file to get a green run. If a rule looks wrong, stop and ask.
- Keep `docs/STATUS.md` up to date.
- Never push.
- Don't open `data/evals/` unless you're asked to.
- Everything must work on Windows: write `package.json` scripts as `uv run` commands or `.mjs` files.

## Swarm, evaluation and improver checks

Run `npm run check` with the development `.env` set aside and provider, auth and judge variables unset. Python exercises concurrency, recovery, evaluation scoring, judge grading, versioning, budgets, permissions and keep-or-rollback against private SQLite files with stub models, judge and auth. Playwright starts isolated services on 5174 (dashboard), 8010 (backend), 8003 (agent receiver), 8004 (Supabase Auth stand-in) and 8005 (judge stand-in). Every spec signs in with the stand-in handler; agent routes send the fixed backend key and handler routes use the handler token. The receiver records dispatch, evaluation and round starts. Sign-off is checked directly in the backend, without a receiver call. Restore the development environment after the check.

For real-model acceptance, run `npm run seed` once, start `npm run dev`, and start a dispatch at N=3 from the queue page. Stop it partway by killing every process listening on port 8002, then restart `npm run dev` and start a dispatch at N=25. Compare the runs' claim start times and confirm claims left in progress keep their thread and attempt. The N=25 run should take well under the sum of its claims' times. Sign off a held claim and check the paid amount, handler and time on the dashboard; the claim is decided and paid once without the agent service. During the runs, sample `SELECT count(*) FROM pg_stat_activity WHERE usename = 'postgres'` through the read-only Supabase connector; keep it at 12 or below.

Run a whole-set evaluation at N=25 and the held-out `tiny` set at N=5 from the Scoreboard. Check every measure, including average grade and judge cost, confirm the queue counts are unchanged, and open an evaluation claim to confirm it has no sign-off form. Find the N=25 dispatch's claims together through their Langfuse run tag. Prefer GPT-6 Luna; if OpenRouter returns HTTP 402, repeat through the OpenRouter Free selector and record that deviation.

For improvement acceptance, after one `npm run seed` and with `npm run dev` running on the default model, sign in as Dana Whitfield. Run two rounds from the Improvement page: reject the first proposal with a reason, approve the next one, then approve the remaining reviews. Confirm the round stages, before-and-after held-out scores, verdicts, costs, diffs and one Langfuse session for each round's improver work. Report how far version 1's two held-out runs differed on each measure beside the noise and tolerance. Start a live N=25 dispatch on the current version; sign in as Marcus Oyelaran and confirm he cannot sign off its held payout or change settings; sign in as Dana and sign off and pay the same claim. Capture every page in light and dark mode for a fresh design review, and report Luna spend under `$1`. With `MODEL_NAME` set, the claim agent and improver use the free model at effort `default` and the judge is skipped, so students on the free route build and test without live rounds.

## Security and deployment checks

Run `npm run check` with the root `.env` set aside and provider, auth and judge variables unset. It covers the fixed test API key and access classes, the backend with no key set, the agent service refusing to start without the key, the shared agent client sending `X-API-Key` even when the key is set after import, the hidden-instruction screen (flagged, passed, resumed, retried, failed and timed out), the screening model selection, the eight-operation agent document, limit-first payment, direct sign-off, static dashboard serving, the Lambda handler, Lambda connection settings and the isolated server-group import.

For live acceptance, run `npm run seed` once with the default model and start `npm run dev`. Verify the signed-in Dana dashboard shows 26 claims including CLM-1901, `GET /api/health` is open, an agent route without the key returns 401, shared reads accept the handler token or the key, and handler-only actions refuse the key alone. Run `uv run -m agent CLM-1001` and dispatch the remaining claims. Confirm CLM-1901 is referred with a zero payout and the security check's reason, and that no claim-agent model call is recorded for it; run the evaluation set's `tiny` five-claim evaluation and confirm none is flagged. Sign in as Dana and sign off a held payout; confirm it is paid once with Dana's name and sign-off time and no agent-service call. After `npm run build`, start the backend alone with uvicorn and open `http://127.0.0.1:8000`: Dana signs in and sees the claims, dashboard pages load on refresh, and unknown `/api/` paths return JSON 404. With `AWS_LAMBDA_FUNCTION_NAME` set and `DATABASE_URL` on port 6543, start the laptop backend and confirm a signed-in handler reads claims.

Build a temporary Lambda-style package with Linux x86_64 Python 3.12 wheels from the `server` group, `backend/`, the data files the backend reads and `dashboard/dist/`, excluding tests, caches and agent code. Confirm it imports and runs from its own contents, reads only inside the package and writes no files, and report its zipped size under Lambda's 50 MB limit. Do not create, change or delete any AWS resource. Record live model spend and the package size in `docs/STATUS.md`. If OpenRouter returns HTTP 402, repeat the live run through `openrouter/free` and record the deviation; if it rate-limits a concurrent run, resume at a lower N and record that deviation too.
