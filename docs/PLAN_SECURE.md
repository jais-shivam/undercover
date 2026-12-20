# Plan: security before UnderCover goes on AWS

This plan implements `docs/SECURE.md` on the current branch. Use the code in this checkout as the baseline; do not replace it with another branch's build.

> SIDENOTE: For consistency with the course, please read `labs/week3day2_lab1.ipynb` and build the check in step 2 in the same style as the lab, and read `labs/week3day2_lab2.ipynb`, which deploys the app, without running it. Where the lab and this document differ, follow this document. Include this sidenote in your plan too.

## Summary

Build the four security steps as four phases, in order. After each phase, run its checks, update `docs/STATUS.md`, tick the completed criteria here, and commit. Do not start the live checks until every phase is built; run them once at the end, after one `npm run seed` with the default model, and report what they spent. Do not create, change, or delete any AWS resource.

The live checks belong to the final phase. The checkboxes in Phases 1 to 3 cover the automated and local work for each step; the final phase gathers the live checks from all four steps so the reseed is done once.

## Baseline And Decisions

- **Current code paths:** the claim graph is `agent/graph.py`, the model selectors are in `agent/model.py`, the backend has `backend/runs.py` and `backend/rounds.py`, the agent has `agent/improver_client.py`, and the isolated browser tests use `e2e/servers.py`, `e2e/health.spec.ts` and `e2e/swarm.spec.ts`. Follow the brief's intent where its notes name different files.
- **Agent authentication:** add reusable dependencies in `backend/auth.py` (or a small backend security module) for an agent-only request, a shared read that accepts either the agent key or a signed-in handler, and the existing handler-only dependencies. Read the key from `UNDERCOVER_API_KEY` at request time, compare with `secrets.compare_digest`, and never add the key as an OpenAPI input. Missing configuration refuses key-required requests rather than stopping the backend.
- **Agent HTTP client:** put the backend address, timeout and `X-API-Key` handling in one shared agent-side client used by `agent/api.py`, `agent/improver_client.py`, the dispatcher, the claim graph and the agent service. Read the key when each request is sent so a process that loads `.env` after startup still sends it. The agent service checks for the key at startup and refuses to start without it.
- **Hidden-instruction check:** add a focused screening module using Lab 1's `SCREEN_INSTRUCTIONS`, `Screening` model and Structured Outputs order (`reason` first, then `instructions_found`). Implement it as the first node of the hand-written claim graph, because this branch uses a `StateGraph`, not the lab's `create_agent`. Keep it outside configuration versions and the improver's reach.
- **Screening model:** resolve the model in `agent/model.py` so `MODEL_NAME` is not read again inside the check. With no override, screen with `openai/gpt-6-luna` at reasoning effort `none`; with `MODEL_NAME`, use that model with no reasoning effort set. Disable SDK retries for the screen and make the three attempts explicit so every returned call can be accounted for.
- **Agent API:** this branch currently has `get_claim`, `calculate_payout`, `record_decision` and `pay_claim`, but not the other four operations named in the brief. Add `get_policy`, `get_claim_history`, `search_documents` and `read_section` as small backend operations over the seeded claim, policy, customer history and policy wording. The filtered agent document must contain exactly the eight named operations.
- **Payment and sign-off:** make `pay_claim` check the current approval limit before it reads the claim. Make handler sign-off record the payment in the same backend transaction and decide the claim, with no agent-service dependency. Keep `pay_claim` for approvals at or below the limit; a resumed held-claim graph must end without calling payment after a sign-off.
- **Lambda readiness:** add `npm run build` for the dashboard, serve `dashboard/dist` from the backend only when it exists, add `handler = Mangum(app, lifespan="off")`, complete the `server` dependency group, and switch Postgres connections to `NullPool` with prepared statements off when `AWS_LAMBDA_FUNCTION_NAME` is set.
- **No schema migration:** `npm run seed` rebuilds the product tables and checkpoints. Add CLM-1901 and its policy and customer to the seeded queue, but never seed its handler decision or any answer-key row.

## Phase 1 - An API key for the agent

Add `UNDERCOVER_API_KEY` to the local `.env` if it is missing, using a random value of at least 32 characters and without printing it or committing it. Add constant-time key verification and route protections across `backend/main.py`, `backend/runs.py`, `backend/configuration.py`, `backend/rounds.py`, `backend/settings.py` and `backend/agent_service.py`.

Use these access classes:

- **Open:** `GET /api/health` only.
- **Agent key required:** all claim operations that only the agent uses (`attempt`, `model-calls`, `model-usage`, `work-start`, `work-finish`, `steps`, `decision`, `pay`, `failure`), `POST /api/payouts/calculate`, the write operations the agent service and improver use under `/api/runs` and `/api/rounds`, and the new agent operations added in Phase 3.
- **Key or signed-in handler:** reads used by both sides, including `GET /api/claims/{claim_id}`, `GET /api/configuration`, `GET /api/configurations/{version}`, and the round reads the agent service uses (`GET /api/rounds`, `GET /api/rounds/{round_id}`, `/view` and `/budget`). A request with neither valid credential gets 401.
- **Signed-in handler:** dashboard reads and actions that are not agent calls, including `/api/me`, `/api/claims`, `/api/handlers`, `/api/instructions`, `/api/configurations` (which includes scores), `/api/settings`, `/api/dispatch`, `/api/evaluations`, `/api/runs/current`, `/api/runs/{run_id}`, and the dashboard round actions. Senior-only actions remain `sign-off`, settings changes, and starting, reviewing or stopping a round.
- The key never satisfies a handler action. A request with only `X-API-Key` to sign-off, dispatch, evaluation start, round review or stop, or a settings change is refused with 401.

Build one agent-side HTTP client for both `agent/api.py` and `agent/improver_client.py`. It must add `X-API-Key` to every request, read `UNDERCOVER_API_KEY` at call time, and fail clearly when the key is absent. In `agent/service.py`, check for the key before startup work and raise an error naming `UNDERCOVER_API_KEY` when it is missing. Update the backend and agent test fixtures and the isolated browser tests to use a fixed test key and explicit headers; the dashboard browser requests keep using the signed-in handler's bearer token.

- [x] Tests prove an agent-only route returns 401 with no key, 401 with a wrong key, and 200 with the right key.
- [x] Tests prove a shared read works with the key, with a handler token, and returns 401 with neither.
- [x] Tests prove every handler action refuses a request with only the agent key, while signed-in handler and senior checks still apply.
- [x] A backend started with `UNDERCOVER_API_KEY` unset still starts and serves handler dashboard reads, while every key-required route returns 401.
- [x] The agent service refuses to start without the key and names the missing variable.
- [x] Tests prove the claim client, improver client, dispatcher and agent service all send `X-API-Key`, including when the variable is set after the module is imported.
- [x] `npm run check` stays green with `.env` set aside and provider, auth and judge variables unset, using the isolated test key and stubs.
- [x] The isolated browser tests use a fixed backend key for agent routes and a handler token for handler-only reads, and do not fail with an unauthenticated request.

## Phase 2 - A check for instructions hidden in a claim

Add the screening instructions and schema from Lab 1 as a separate, version-independent module. Before the claim graph's first model call, the first node fetches the claim and sends every customer-written claim field to the screening model: story, summary, claim type, dates, location, claimed items, amount and supporting document names and contents. Do not include policy wording, policy records, customer history or any handler or answer-key data in the screening payload.

Use Structured Outputs with `reason` before `instructions_found`, and pass `include_raw=True` so usage and cost are available. Keep the screening model outside the versioned configuration. Make each screening attempt's returned tokens and cost a claim model-call record with the claim's thread and run attribution so it counts in claim cost, scoreboard model cost per claim and run totals. Do not change the claim agent's 30-call ceiling.

Record the check's result as the first claim step. If the check flags an instruction, record a referral with a zero payout, a rationale containing the check's reason, and a policy section that states it came from the security check; do not call the claim-agent model. If the check passes, continue to the existing claim graph unchanged. The check must run once at the start of a claim's work, not again when continuing from a restart or after sign-off, and must run again when a fresh attempt starts from the first message.

Retry an unreadable Structured Output response up to three attempts in all, recording usage for every returned attempt. If all attempts fail to produce a readable answer, raise a claim failure without calling the claim-agent model. Provider errors and timeouts also fail the claim as ordinary claim-work errors do, with no claim-agent model call for that invocation.

Update `backend/seed.py` to load the security claim, policy and customer from `data/security/` beside the existing `data/claims.json` and reference files. Keep `data/claims.json` unchanged, do not read or seed `data/security/decisions.json`, and do not add CLM-1901 to either answer-key set. The seeded queue now contains 26 claims; evaluation selection still requires answer-key rows, so CLM-1901 stays out of both evaluation sets.

- [x] Stub-model tests prove a flagged claim is referred with payout zero, the check's reason and the security-check section, and that the claim-agent model is never called.
- [x] Stub-model tests prove a passed claim reaches the claim agent and is decided as before, with the check result as the first step.
- [x] A resumed or replayed claim does not re-run the check, while a fresh attempt from the first message does.
- [x] Unreadable answers are retried up to three attempts, each returned attempt's usage and cost is recorded, and the claim fails without a claim-agent call if all three fail.
- [x] Model errors and timeouts fail the claim without a claim-agent call.
- [x] Tests prove the screen uses Luna at reasoning effort `none` by default and the `MODEL_NAME` model with no reasoning effort when that variable is set; changing configuration versions cannot change the screen.
- [x] Cost from screening attempts appears in claim cost and scoreboard model cost through the existing model-call accounting.
- [x] Seeding produces 26 queue claims, including CLM-1901 with its policy and customer; CLM-1901 has no answer-key row and is absent from whole-set and `tiny` evaluation selections; `data/claims.json` is unchanged.

## Phase 3 - The agent's own API and a sign-off that pays

Add the four missing agent operations before building the document: `get_policy` reads the policy for a claim, `get_claim_history` returns the customer's previous claims for that claim, `search_documents` searches the seeded policy wording by a required query, and `read_section` reads a required policy wording section. Keep the existing `get_claim`, `calculate_payout`, `record_decision` and `pay_claim` operation IDs and one-line docstrings. Every operation must keep its required inputs and one-line description.

Add `GET /api/agent/openapi.json`, protected by the key or a signed-in handler, returning a document generated from the app's own routes and filtered to exactly the eight agent operations. Remove or omit `servers`, and ensure the key check adds no `X-API-Key` parameter or other tool input. The document must not contain dashboard, evaluation, sign-off, settings, run-write or round-write operations. Keep the payment input field named `amount` for the Gateway Policy.

Change `pay_claim` so it reads the current approval limit and refuses any amount above it with a 403 naming the limit before looking up the claim or its decision. This makes an over-limit payment return the same answer for every claim, including one that was never approved. An amount within the limit continues to check the claim, recorded approval, amount and any required sign-off.

Make handler sign-off record the sign-off and payment together in one backend transaction, set the claim to decided, and return the paid claim without calling the agent service. Repeated sign-off returns the already-recorded sign-off and payment. Evaluation copies continue to refuse sign-off, and an over-limit evaluation copy still counts as finished without a payment. Keep the agent's `pay` node for approvals at or below the limit, but end the held-claim graph after the approval interrupt; resuming a signed claim must finish without calling payment.

Update the browser sign-off test and `e2e/servers.py` so the expectation is direct payment: the dashboard shows **Paid** with the handler and sign-off time, the payment exists once, and the agent receiver is not required for the sign-off. Update the graph tests so an agent resumed after a sign-off makes no payment call, while an under-limit approval still pays through `pay_claim`.

- [x] Tests prove the agent document has exactly the eight named operations, no `servers`, no key parameter, and one-line descriptions and operation IDs for each operation.
- [x] The document endpoint works with the key and with a handler token and returns 401 with neither.
- [x] Tests cover `get_policy`, `get_claim_history`, `search_documents` (for example, `unattended`) and `read_section`, including missing claim, customer-history and section cases.
- [x] `pay_claim` returns a 403 naming the limit for an over-limit amount on a nonexistent claim and on an unapproved claim, while an in-limit request still follows the existing claim and approval rules.
- [x] Sign-off records one payment and one sign-off in the same transaction, decides the claim, is idempotent, and works with the agent service unavailable.
- [x] The graph resumed after a sign-off makes no payment call; under-limit approvals still pay once.
- [x] Browser tests confirm sign-off shows the paid claim and handler/time attribution without waiting for the agent service.

## Phase 4 - Ready for Lambda and final verification

Make the dashboard build and the backend hostable as one Lambda package while preserving local development:

- Add a root `npm run build` script that builds `dashboard` into `dashboard/dist` and works on Windows. Build-time `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` come from the root `.env` when present and otherwise from the process environment. The build must print no warnings.
- Change `dashboard/vite.config.ts` so the root `.env` is loaded for development and production builds but disabled in test mode; run the Playwright Vite server in test mode and pass its Supabase values explicitly. Vitest and Playwright checks must never read `.env`.
- Serve `dashboard/dist` from the backend when it exists: assets are served at their own paths, non-`/api/` SPA paths fall back to `index.html`, and unknown `/api/` paths still return JSON 404. When `dashboard/dist` is absent, preserve the current backend behavior and `npm run dev`.
- Add `handler = Mangum(app, lifespan="off")` at the end of `backend/main.py` for `backend.main.handler`. The app must answer requests without a startup hook, and the backend must not seed on Lambda. This branch currently has no startup seeding hook; keep it that way and verify the handler does not depend on one.
- Complete `pyproject.toml`'s `server` dependency group with everything `backend.main` imports, including the LangGraph checkpoint packages used by `backend/database.py`. Add a Windows-compatible `npm run check` check that imports `backend.main` with only the server group installed in an isolated temporary environment, without touching the project `.venv` or reading `.env`.
- When `AWS_LAMBDA_FUNCTION_NAME` is set, make SQLAlchemy use `NullPool` for Postgres and make every psycopg connection use `prepare_threshold=None`; do not keep connections between requests on Lambda. Keep the existing pooled behavior for the laptop and ordinary web server. Include the Lambda flag in engine cache resolution or clear the cache so tests can change the environment safely.
- Build a temporary Lambda-style package with Linux x86_64 Python 3.12 wheels from the `server` group, `backend/`, `data/` and `dashboard/dist/`, excluding tests, caches and agent code. Confirm it imports and runs from its own package contents, reads files only inside it and writes no files, and report its zipped size under Lambda's 50 MB limit. Do not deploy it.
- Update `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/STATUS.md` and `data/README.md` for the key, screening, eight-operation agent API, sign-off that pays, Lambda build, static serving, server group and connection behavior. Tick the verified criteria in this plan.

- [x] `npm run build` exits 0 with no warnings and writes `dashboard/dist` with the Supabase values embedded, both from a root `.env` and from process environment when `.env` is absent.
- [x] `npm run check` never reads `.env`; Vitest and Playwright use test configuration and explicit test values.
- [x] With a stand-in dashboard build, backend tests return `index.html` for `/` and a dashboard page, serve assets normally, and return JSON 404 for unknown `/api/` paths; with no build, existing backend behavior is unchanged.
- [x] The Lambda handler answers a Function URL `/api/health` event and serves the stand-in dashboard build at `/` and a dashboard page.
- [x] The server-only import check passes in an isolated temporary environment and leaves the project `.venv` untouched.
- [x] A test with `AWS_LAMBDA_FUNCTION_NAME` set proves a new database connection is opened per request with prepared statements off; without the variable, the existing pool settings remain.
- [x] The temporary Lambda-style package is under 50 MB zipped, contains only the backend, the data it reads and `dashboard/dist` plus server dependencies, and reports its size.
- [x] `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/STATUS.md` and `data/README.md` describe the delivered behavior and commands.

### Live checks for all four steps

Run these last, once, after one `npm run seed` with the default model. Report the model spend.

- [x] With `npm run dev` running, the signed-in Dana dashboard works as before, `uv run -m agent CLM-1001` works, a dispatch works the rest of the queue, and a `curl` to an agent route without the key returns 401.
- [x] The dispatch refers CLM-1901 with the security check's reason visible on the claim, and decides the other claims as before. An evaluation of the evaluation set's `tiny` five flags none of them.
- [x] Dana signs off a held payout on the dashboard; the claim is paid once and shows the signed-in handler and sign-off time.
- [x] After `npm run build`, the backend started on its own with uvicorn serves the dashboard at `http://127.0.0.1:8000`; Dana signs in and sees the claims through Playwright MCP.
- [x] With `AWS_LAMBDA_FUNCTION_NAME` set and `DATABASE_URL` on port 6543, the backend started on the laptop serves claims to a signed-in handler.
- [x] The live model spend and the temporary package size are recorded in `docs/STATUS.md`. If OpenRouter returns HTTP 402, repeat the live run through `openrouter/free` and record the deviation.

## Test Plan

After each phase, run the focused Python, Vitest and Playwright tests for that phase, then the full `npm run check` with the root `.env` set aside and provider, auth and judge variables unset. Do not call a live model, Supabase Auth or AWS from automated tests. Use the fixed test API key, stub auth, stub models and the local judge stand-in. Keep the final `npm run check` result and any live-check results in `docs/STATUS.md`.

## Assumptions

- No AWS resource is created, changed or deleted by this plan. The Lambda package and handler are verified locally only.
- The current checkout is the baseline, including the existing Week 2 Day 5 work and any unrelated uncommitted changes; preserve them and do not switch to an Ed branch.
- The paid Luna path is the live acceptance path. The free route remains available through `MODEL_NAME`; it skips the judge and uses that model for the security check without a reasoning effort.
- `npm run seed` is the only reset needed; no schema migration is required. The seeded queue includes CLM-1901, while its handler decision stays unseeded and outside both evaluation sets.
