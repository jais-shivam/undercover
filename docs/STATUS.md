# Running UnderCover

The claims workspace supports handler sign-in, the queue, claim evidence, agent activity, versioned configuration, business settings, handler sign-off and payment records. Handlers start dispatches and evaluations from the dashboard. A model-free dispatcher works each run's claims with up to N claim agents, while each claim keeps its own durable thread. The Scoreboard compares the agent with the handlers' saved decisions and grades its explanations against the handlers' reasons. The Improvement page runs durable improvement rounds with an improver agent, and the Configuration and Settings pages show versioned changes and business limits.

## Start the app

From the repository root on macOS or Windows, with Python 3.12 and Node 26 installed:

```sh
uv sync
npm install
npm run seed
npm run dev
```

Open the dashboard at `http://localhost:5173`. The backend listens on `http://127.0.0.1:8000` and the agent service on `http://127.0.0.1:8002`. Stop the development services with Ctrl+C.

Handlers sign in with their Supabase account. Set `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` in the root `.env`, and create Dana Whitfield, Marcus Oyelaran and Priya Raman in Supabase with sign-ups disabled. The backend verifies the bearer token against the project's JWKS and resolves the handler by email. Dana can sign off over-limit payouts, change settings, and start, stop or review improvement rounds. Marcus and Priya can start dispatches and evaluations but cannot take those senior actions. `HANDLER_PASSWORD` is only for manual browser checks and is not sent to the production dashboard.

`npm run seed` rebuilds the product tables, restores the 25 queue claims, both evaluation sets and the starting settings, resets configuration and recipe version 1, empties runs, rounds and the Scoreboard, and clears checkpoints. Seed once before a fresh acceptance run. Preserve the seeded database when testing a restart.

The seed and development commands read the root `.env` file when present. Set `DATABASE_URL` to the Supabase **session pooler** connection string to use the `undercover` schema. With the variable absent, records and checkpoints use the local `undercover.sqlite3` file. `UNDERCOVER_SQLITE` selects another local file. `UNDERCOVER_AGENT` and `UNDERCOVER_BACKEND` override the default agent and backend addresses.

For real model calls, set `OPENROUTER_API_KEY`. The starting configuration uses `openai/gpt-6-luna` at low reasoning effort; `openrouter/free` is the free alternative. The optional `MODEL_NAME` selects a single model for the claim agent and improver: it becomes the only allowed model at effort `default` and price zero, and the judge is skipped. The judge uses Jev `typesafe/jev-1.13` through OpenRouter's Decisions endpoint. `OPENROUTER_DECISIONS_URL` overrides the decisions origin; it defaults to `https://openrouter.ai`. Langfuse tracing uses `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL`.

## Work claims

On the queue page, choose 1 to 25 claim agents at once (3 by default) and select **Start dispatch**. The dispatcher uses the current configuration and works every waiting or in-progress claim, oldest submitted first. Only one dispatch or evaluation runs at a time. The run panel shows the configuration version, each claim's status, model cost and work time, and its finished summary shows approvals, declines, referrals, payouts waiting for sign-off, claims left for a handler and claims still in progress.

With the app running, the single-claim command still works from a second terminal:

| Command | Result |
| --- | --- |
| `uv run -m agent CLM-1001` | Recover interrupted work, then work this claim with no run attribution. |

For an approval over the approval limit, sign in as Dana, open the held claim and choose **Sign off payout**. The signed-in handler is recorded with the sign-off time. The agent resumes from its saved state and records payment. A committed sign-off survives an unavailable service; the next run or single-claim command picks it up.

## Evaluations

Open **Scoreboard**, choose 1 to 25 agents, a set (`Evaluation` or `Held out`) and a size (`Whole set` or the five `tiny` claims), then start. The evaluation uses the current configuration. Evaluation copies get IDs such as `EVAL-<run prefix>-CLM-1007`. They stay out of the queue, cannot be signed off and have their checkpoints cleared when the evaluation finishes. A held payout counts as finished.

**Configuration** lists every instruction, model and reasoning version with its held-out scores and a readable diff from the version before. **Settings** shows the approval limit, improvement objectives, noise, tolerance, round spending limit, improver concurrency and allowed models. The seeded values are a $1,000 approval limit, accuracy objective 0.6, grade objective 1.0, noise 0.10/0.15/0.15/0.15, tolerance 0.10/0.15/1.0/0.25 (accuracy, grade, model cost per claim and time per claim), a $0.50 round limit and improver concurrency 25. Dana can save changes; Marcus and Priya can review them. The allowed models and their prices come from `data/models.json`.

When an evaluation finishes, the backend grades each decided explanation with Jev in parallel, using a ten-second timeout and no SDK retries. An undecided claim receives F locally. A failed judge call or a free-model evaluation stays ungraded and is left out of the grade average. Judge cost is stored separately from claim-agent cost.

The Scoreboard lists evaluations newest first and shows decision accuracy, accuracy within one dollar, average grade, judge cost, mistake cost, straight-through rate, model cost per claim, time per claim and whole-run time. Each evaluation opens to every claim's handler and agent decisions, grade letter, same-grounds and same-section checks, highlights misses and links to the copy's claim page. A check renders yes at 0.5 or above.

## Improvement rounds

The agent service runs improvement rounds with a durable improver thread. A round snapshots the improvement settings and recipe, fills missing whole-set baseline runs, and pauses for a senior handler's review before creating a version. The improver has four tools, cannot propose a model or effort outside the allowed list, is capped at 30 model calls, and records its cost separately from evaluation and judge cost. An evaluation that would exceed the round limit is refused; one cut short by the limit stops without starting more claims and is rolled back. Approved changes are evaluated once on the evaluation set and twice on the held-out set, then kept or rolled back by the configured rule. Stopping before a verdict leaves the current version unchanged; stopping after a verdict keeps it. The service exposes `POST /rounds`, `POST /rounds/{round_id}/review` and `POST /rounds/{round_id}/stop`, and the backend exposes the round read, budget and state routes. Langfuse uses one session for each round's improver work and tags evaluation claims with both round and run.

**Improvement** polls the backend without discarding the last successful view. The page shows each round stage, proposal and recipe diffs, model and effort changes, costs, before and after held-out scores, the SVG accuracy and grade trend, newest-first round history and recipe versions. A senior handler confirms start, stop and proposal review actions; other handlers see why the controls are disabled. Rejection accepts an optional reason that returns to the improver.

All pages share page headers, spacing, buttons, status labels, confirmation dialogs, right-aligned numeric tables and loading, empty and error states that name the next action. Navigation marks the current page. Light, dark and system appearance is applied before render and stored in the browser. Polling keeps stable dimensions, and the held-out trend chart is drawn in SVG with no added chart library.

## Recovery and connections

A stopped dispatch leaves each claim on its own thread and attempt. The next dispatch picks up claims left in progress and starts waiting claims. Rate limits and timeouts retry the same claim from its saved step; exhausted retries leave the claim in progress for the next dispatch. Other failures return the claim to waiting for one more try in the same dispatch. If both fail, a handler sees the claim in the queue.

The agent service shares at most four checkpoint connections across its claim agents. The backend pool allows three, so a development run stays below the 12 Postgres connections used by the session pooler.

## Verification

`npm run check` uses stub models, a local judge stand-in, a Supabase Auth stand-in and no provider keys or readable `.env`. It covers dispatcher concurrency, rate-limit and timeout retry, exhausted retries, a second try after another failure, run selection and summaries, cost and work-time attribution, evaluation copy isolation, held-out `tiny` selection, sign-off refusal, checkpoint clearing and hand-computed scores. It also covers the judge's score and letter, local F grades, failed and free-model exclusions, separate judge cost, grading 25 claims in parallel, auth refusals, permissions, current-version attribution, approval-limit snapshots, diffs, budgets, version keep and rollback, settings snapshots, proposal review, stop and restart behavior, and client boundaries. Playwright starts isolated services on ports 5174, 8010, 8003, 8004 and 8005; it confirms sign-in, current-page navigation, dispatch and evaluation starts, bounded numeric scoreboard cells, the round proposal review/settings/theme flow, and sign-off.

The latest local verification passed with 112 Python tests at 90.34% coverage, 34 dashboard tests at 87.04% statement coverage, and five Playwright tests. It ran with `.env` absent and provider, auth and judge variables unset.

Live model acceptance depends on Supabase Auth users, OpenRouter credit and rate limits. Use GPT-6 Luna first and keep live spend under `$1`. If OpenRouter returns HTTP 402, repeat the same runs through the OpenRouter Free selector and record the deviation here. The default and free runs cost the same per claim at any N; the free model limits requests per minute, so a lower N may be needed.
