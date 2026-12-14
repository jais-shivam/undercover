# Plan: a swarm of claim agents and a scoreboard

This plan implements `docs/SWARM.md` on the durable-state product delivered for Week 2 Day 3.

> SIDENOTE: For consistency with the course, please read `labs/week2day4.ipynb` and build the dispatcher in the same style as the lab. Where the lab and this brief differ, follow the brief.

The dispatcher follows the lab's model-free LangGraph shape: list the claims, fan out with one `Send` per claim, run `work_claim` with `max_concurrency` set to N, and use a retry policy. Unlike the lab, every claim keeps its own thread and its own durable saver because a claim can wait days for sign-off.

## Phase 1 - Model choice, cost and time

Make the default model GPT-6 Luna at low reasoning, keep `MODEL_NAME` as the single-claim and environment override, and offer OpenRouter Free with no reasoning effort. Record each reply's OpenRouter token usage and cost, and record the work interval around every claim invocation, including failed attempts. Attribute both records to a nullable run ID.

- [ ] A stub-model test proves the default is `openai/gpt-6-luna` with `low` reasoning, `openrouter/free` resolves to `none`, and `MODEL_NAME` overrides both.
- [ ] A stub-model test proves token counts and reported cost are stored after a reply, with both null and populated run IDs.
- [ ] A stub-model test proves two invocations around a sign-off produce two work intervals, and the interval between sign-off and resume is absent.
- [ ] Failed attempts also produce a work interval and keep their run attribution.

## Phase 2 - Dispatcher and recovery

Replace the queue agent with `agent/dispatcher.py`, a model-free LangGraph graph. The graph lists the run's claims, sends one claim to `work_claim` per `Send`, caps concurrency at N, retries rate limits and timeouts through `RetryPolicy`, and never stops the dispatch for one bad claim. Give each claim its own saver from a process-wide pool capped at four connections. Remove the queue agent, its middleware, queue-run plumbing, `--limit` and the no-argument CLI mode.

- [ ] A stub-model test proves no more than N claims are worked at once.
- [ ] A rate-limit retry resumes the same thread and attempt and records one decision.
- [ ] Exhausted rate-limit or timeout retries leave the claim in progress and still mark the dispatch finished.
- [ ] Any other error returns the claim to waiting and the same dispatch tries it once more; a second failure leaves it for a handler.
- [ ] No claim is decided or paid twice after replay.
- [ ] `uv run -m agent CLM-1001` still works, and `uv run -m agent` and `--limit` are gone.

## Phase 3 - Service and dashboard dispatch

Add the one-active-run service and backend run lifecycle. The service creates the run through the backend, answers `202` immediately, refuses a concurrent start with `409`, and marks stale running runs stopped on startup. The queue page chooses N from 1 to 25 (default 3), chooses the model, starts a dispatch, shows start errors, and shows every claim in the run with status, cost, time and the finished record-built summary.

- [ ] Backend tests prove selection is oldest first across waiting and in-progress claims, skips claims being resumed after sign-off, and allows one active run.
- [ ] The summary counts approvals, declines, referrals, held payouts, failures left for a handler and claims still in progress from stored records.
- [ ] Dashboard tests prove dispatch payloads include N and the model, the run panel shows claim states and totals, and a service failure is visible.
- [ ] A second start is refused without creating a second run.
- [ ] Stale running runs become stopped when the service starts.

## Phase 4 - Evaluations and answer-key isolation

Seed held-out claims and both sets' handler decisions into tables no claim operation reads. At evaluation start, copy the chosen set into the claims table with new IDs, keep copies out of the queue and later dispatches, refuse sign-off, count an over-limit approval as finished, clear checkpoint state when a copy finishes, and mark a part-run evaluation stopped.

- [ ] Backend tests prove whole-set and `tiny` selection, deterministic copy IDs, and unchanged queue counts.
- [ ] `get_claim` on a copy contains no handler decision, payout target or answer-key data.
- [ ] Sign-off on a copy is refused.
- [ ] An over-limit approval counts as finished without a payment, and each finished copy's checkpoints are cleared.
- [ ] An interrupted evaluation is recorded as stopped.

## Phase 5 - Scoreboard and Langfuse

Compute the brief's measures from stored evaluation records: decision accuracy, accuracy within a dollar, mistake cost, straight-through rate, model cost per claim, time per claim and whole-run time. Undecided claims count as referrals. Add the Scoreboard page with newest-first evaluations, start controls, per-claim comparisons, highlighted misses and links to claim detail. Tag every claim trace with its run ID while preserving the claim/thread session.

- [ ] Hand-computed backend tests cover every measure, including an undecided referral.
- [ ] Dashboard tests prove the scoreboard lists every measure, highlights misses and links to each claim.
- [ ] A trace test proves the claim session is unchanged and the run ID appears in `langfuse_tags`.

## Phase 6 - Checks and documentation

Run `npm run check` with `.env` set aside and provider variables unset. Run the brief's live checks with GPT-6 Luna first; if OpenRouter still returns HTTP 402, repeat through the free-model selector and record the results and any rate-limit deviation. Verify the N=3 kill/restart, N=25 continuation, sign-off within five seconds, at most 12 Postgres connections, evaluation runs, unchanged queue counts and Langfuse run lookup.

- [ ] `npm run check` exits 0 with `.env` set aside.
- [ ] The live kill/restart and N=25 continuation checks are recorded in `docs/STATUS.md`.
- [ ] Sign-off still pays within five seconds and the database stays within 12 Postgres connections.
- [ ] Whole-set and held-out `tiny` evaluations appear with every measure and leave queue counts unchanged.
- [ ] The N=25 dispatch's claims are found together by their Langfuse tag.
- [ ] `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md` and `docs/STATUS.md` describe the delivered product.
