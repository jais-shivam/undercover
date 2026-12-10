# Durable state for claims

A handler's sign-off should release the payment the agent already worked out. A restart should pick up the same claim, thread and attempt. The backend owns the decision, sign-off and payment records. LangGraph remembers which step to run next.

This checkout has a health route, a health-check agent and a dashboard status page. The pilot plan (`docs/PLAN.md`) is absent. The phases below build the queue, claim records and handler screens required by the pilot spec and the durable-state brief as each becomes necessary.

> For consistency with the course, read `labs/week2day3.ipynb` and follow its style for state, nodes, conditional edges, checkpoints and interrupts. Where the lab and the brief differ, follow `docs/DURABLE.md`.

During implementation, add tests with each phase, tick the verified criteria here, update `docs/STATUS.md` and commit with the pre-commit hook.

## Phase 1 — Bring payout calculation and tracing into the product

Port the rules in `labs/week2day1_payout.py` into the backend. Read policy and plan limits there and use `payout_approval_limit` from `data/company.json`. Give the claim agent a `calculate_payout` tool backed by HTTP and instructions to use its result. Attach the Langfuse `CallbackHandler` from `labs/week2day1.ipynb` to every claim invocation. Derive the session ID from both identifiers (`<claim_id>/<thread_id>`) on starts and resumes, and flush traces when a claim pauses or finishes.

- [x] `POST /api/payouts/calculate` takes a policy ID, benefit, covered lines and amount paid by others. For Economy policy `POL-2007`, a $239.99 suitcase, three shirts totaling $74.97 and a $100 airline reimbursement, it returns HTTP 200, an itemized calculation, a $24.97 payout and `needs_sign_off=false`.
- [x] Backend tests cover item and add-on limits, aggregate cash, hotel and meal allowances, reimbursements, deductibles, benefit and trip-cost caps, rounding and the zero floor. At the configured limit the flag is false. One cent above it the flag is true. Changing the setting moves that boundary.
- [x] A stub model calls the tool through the backend. A recording callback sees the model and tool steps, a stable session ID across two invocations of one thread, and a distinct ID for a fresh attempt. Tests run with Langfuse credentials absent.

## Phase 2 — Store claims and enforce payment rules in the backend

Use SQLAlchemy Core for one set of queries. When the process receives `DATABASE_URL`, connect through the Supabase session pooler. Otherwise use SQLite. Seed the 25 open claims from `data/claims.json` as waiting, in source order. Load their reference records and policy wording from an explicit list so the held-out claims and handler decisions in `data/evals/` stay outside the queue and the agent's API. Persist queue runs, attempts, thread IDs, steps, decisions, sign-offs and payments. Expose the claim, customer history, policy, wording, handlers and agent instructions through the API.

Set `search_path` to `undercover` on every Postgres connection, including the synchronous `PostgresSaver` connections. Run its `setup()` in that schema. Budget at most four database connections **in total per process**, including overflow and checkpoint connections. Make `npm run seed` read the development environment and reset the product records and their checkpoints together before a fresh run.

- [x] Seeding SQLite twice yields 25 waiting claims, beginning with `CLM-1001`, and zero attempts, decisions, payments or saved threads. `GET /api/claims/CLM-1001` returns its story and documents. After reseeding Supabase, the read-only Supabase MCP server shows the same queue and both sets of tables in `undercover`.
- [x] The decision operation records outcome, payout, reasons and policy section. Declines and referrals become decided. An approval for $1,000 is ready to pay. An approval for $1,000.01 waits for sign-off. The separate payment operation takes the amount and checks the stored approval, amount and required sign-off in one transaction. Tests get HTTP 409 for an unsigned over-limit payment and for an attempt to pay a smaller amount to bypass the limit.
- [x] Signing off records the handler and timestamp and returns the claim in progress with zero payments. Paying then returns the decided claim with one payment bearing that handler and sign-off time. Repeated sign-off preserves the original attribution.
- [x] Replaying an identical decision or payment returns HTTP 200 and the existing claim. Concurrent repeats still leave one row of each kind. A conflicting decision or payment amount returns HTTP 409. Enforce uniqueness per claim in the database. Check every API operation for a unique `operation_id`, a one-line docstring and required inputs.

## Phase 3 — Build the checkpointed claim graph

Build a synchronous, hand-written `StateGraph` with typed state for messages, claim identity, model-call count and proposed decision. Keep the public `run(claim_id, thread_id)` entry point. The model and tools read business data and instructions through the API. Checkpoint the proposed decision before recording it so a replay submits the same payload. Route on the **backend's response**. Declines and referrals end. Approvals ready to pay go to the pay node. Held approvals go to a side-effect-free `interrupt()` node first. The pay node owns the payment API call. Keep `pay_claim` out of the model's tool set and update the instructions to describe calculation and decision-making.

- [x] A stub model takes each route. A held approval has a saved interrupt, its rationale and zero payments. Reopen the graph on the same thread, supply the committed sign-off with `Command(resume=...)`, and observe one payment at the original amount. An approval at the limit pays immediately. Declines and referrals produce zero payments.
- [x] Invoke the graph with `durability="sync"` on starts and resumes. Use a file-backed SQLite checkpointer for the restart test and the synchronous Postgres checkpointer on Supabase. Rebuilding the graph can read the last completed step on a fresh connection.
- [x] The claim timeline records each model, tool, decision, wait and payment step. A backend refusal goes back to the model as a tool result so it can correct its request. A looping stub reaches the 30-model-call ceiling across the attempt, including any structured decision call. A resume preserves that count.

## Phase 4 — Resume work through the agent service and CLI

Add a small agent web service at `UNDERCOVER_AGENT`, defaulting to `http://127.0.0.1:8002`. The CLI starts work through that service. Build the queue agent with `create_agent` and process waiting claims in queue order. Save the run's ordered work, limit and progress, and allocate each attempt and thread before its first graph step. This lets a restarted worker finish the original batch within its original cap.

| What the next run finds | How it continues |
| --- | --- |
| An in-progress attempt interrupted by process exit | Reopen its thread and invoke with `None` at the saved step. If the first checkpoint was never written, initialize the same attempt. |
| A held claim with no recorded sign-off | Leave it waiting while the queue continues. |
| A saved sign-off and an unpaid approval | Read the sign-off from the backend. If the checkpoint is still before the wait, advance to it. Supply the saved sign-off to a pending interrupt, or continue to payment if the thread has passed the wait. |
| An attempt that ended in an execution error | Record the failure and return the claim to waiting. Its next attempt gets a new thread and fresh state. |

- [x] The backend commits sign-off before notifying the service in the background. Test with the service slow and offline. Both requests return the saved in-progress claim promptly. After service restart, the next run pays the signed claim before taking new waiting work.
- [x] Serialize work on each thread. Exercise duplicate notifications, a sign-off arriving as the graph enters its interrupt, and a queue recovery racing a notification. Each case finishes with one decision and one payment. An unsigned hold stays paused.
- [x] In a stubbed, capped queue run, stop the worker after a saved step and recreate it. The next run finishes the same batch in order, with the same thread and attempt count, one decision per claim and five distinct claims worked. Repeat a stop after a decision or payment commits but before its checkpoint. Replay returns the recorded result. Inject a genuine execution error separately and verify that the next attempt increments the count and starts fresh.
- [x] `uv run -m agent` works the queue, `uv run -m agent CLM-1001` targets one claim and `uv run -m agent --limit 5` caps a queue run. Exercise all three with a stub model and verify recovery takes precedence over new work.

## Phase 5 — Put sign-off on the handler dashboard

Build the pilot queue, claim detail with live steps, and read-only instructions using `docs/BRAND.md`. On a held claim, let the handler select their name and sign off. Refresh the detail and queue while the agent pays. Use the saved handler and time on the payment record. Start the backend, dashboard and agent service together with Windows-compatible `npm run dev` scripts. Pass `.env` explicitly to development processes that need it and remove the agent's import-time dotenv loading.

- [x] Dashboard tests show the queue's four statuses, the claim's documents and reasons, the steps and the instructions. With delayed payment, signing off shows **In progress** and removes the sign-off action. Once paid, the detail shows the amount in USD, handler and sign-off time.
- [x] `npm run e2e` starts an isolated dashboard and SQLite backend. Point that backend's `UNDERCOVER_AGENT` at a recording stand-in on **8003**. Click sign-off and verify the stand-in receives the correct claim ID once and can already read its committed sign-off, even with the development agent running on **8002**. Python integration tests exercise actual graph resume and payment.

## Phase 6 — Verify the handoff and recovery

At planning time, the existing `npm run check` stops at Ruff formatting in three files under `community_contributions/msr_sajid/`.

- [x] With `.env` out of the way and provider variables unset, `npm run check` exits 0. Both 80% coverage gates, lint, type checks and Playwright pass using SQLite, stub models and the stand-in. Restore the development environment for live verification.
- [ ] Before each independent real-model run, reseed Supabase with `npm run seed` and cap the run at five claims. Start `npm run dev` with the default OpenRouter model (`openai/gpt-6-luna`, low reasoning effort) and run `uv run -m agent --limit 5`. Record the thread, attempt count and a saved step for an active claim. Kill the agent worker, restart it and reissue the capped command against the **same seeded run**. Verify it continues from that step, the attempt count stays fixed, the claim has one decision and exactly five distinct claims are worked overall.
  - OpenRouter returned HTTP 402 for the default model. The configured `openrouter/free` model resumed the original thread and worked five distinct claims in the crash check. A separate seeded run recorded one decision for each of its five claims. [Live results](STATUS.md#verification)
- [x] In the dashboard through Playwright MCP, open a held claim, select a handler and sign off. Verify that the claim shows as paid with the original amount, handler and sign-off time.
- [ ] Measure at most five seconds from the dashboard click to the **Paid** heading. Supabase recorded payment 1.94 seconds after sign-off. The browser timing script exited while the claim still showed **In progress**.
- [x] Through the Langfuse API, find traces from before and after sign-off in the same claim and thread's session.
- [x] During the live run and resume, sample `SELECT count(*) FROM pg_stat_activity WHERE usename = 'postgres'` through the read-only Supabase MCP server. The highest observed count was five, below the limit of 12.
- [x] Update the queue workflow in `docs/SPEC.md` and verify its Rules section against the original. Document storage, graph, service and tracing in `docs/TECH_STACK.md`, offline and live checks in `docs/PROCESS.md`, and setup, reseeding, ports, both CLI modes, the five-claim cap and verified results in `docs/STATUS.md`.
