# Plan: an improver for the claim agent, and handlers who sign in

This plan implements `docs/IMPROVE.md` on the swarm and evaluation build delivered for Week 2 Day 4.

> SIDENOTE: For consistency with the course, please read `labs/week2day5.ipynb` and build the judge, the configuration's versions and the improver in the same style as the lab. Where the lab and this brief differ, follow the brief.

## Summary

Build the work in six phases: Supabase sign-in, versioned configuration and settings, explanation grading, the durable improver, the Improvement page, then enterprise visual polish and live acceptance. Start with sign-in so every later page is built inside an authenticated session. Update `docs/STATUS.md` after each phase, tick off its criteria here, and commit each completed phase once its checks pass.

Use the current staged Week 2 Day 4 work as the baseline. Commit that work before starting Phase 1; do not replace it with another branch's implementation.

## Interfaces And Decisions

- **Sign-in:** use `@supabase/supabase-js` with `signInWithPassword`, enabled only when both `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` are present. The backend verifies bearer tokens with PyJWT and the project's JWKS, audience `authenticated`, then resolves the handler by email. Missing or invalid tokens return `401`; a known handler without permission returns `403`.
- **Protected actions:** start dispatch, start evaluation, start or stop a round, review a proposal, save settings, and sign off a payout. Reads and service-to-backend run writes stay open until Week 3. Dana can perform every action; Marcus and Priya cannot sign off over-limit payouts, review rounds, stop rounds, or change settings.
- **Current configuration:** dispatches and Scoreboard evaluations no longer accept a model. The backend resolves the current configuration and stores its version on the run. The claim agent receives only that version's instructions, model, effort, and policy wording through a no-scores operation.
- **Version storage:** add configuration and recipe version tables, a current-version marker, round tables, proposal and review records, improver model-call costs, and per-claim judge results. Add nullable `version_id` and `round_id` to runs. Store the approval limit used on each decision so a later settings change cannot alter an existing decision.
- **Handler decisions:** extend the backend-only answer-key records with `reference`, while retaining decision, payout, reason, and `tiny`. Only backend scoring, judge, and improver-view code may read them. No claim operation or claim-agent client gains such a method.
- **New handler APIs:** configuration history with diffs and held-out scores; settings read and update with an audit trail; rounds list, start, stop, and review; evaluation detail fields for version, grade, checks, and judge cost. Reviews use a required body containing proposal ID, approve or reject, and rejection reason.
- **Improver and service APIs:** the agent service owns round start, review forwarding, and stop operations. It records round state, proposals, decisions, and verdicts through backend-only operations. The backend forwards review requests but records nothing itself before the service accepts them.
- **Data files:** add `data/models.json` with Luna, Gemini Flash Lite, and DeepSeek Flash, their permitted efforts, and numeric input and output prices per million tokens. Add `data/improvement.json`; seed objectives `{accuracy: 0.6, grade: 1.0}`, noise `{accuracy: 0.10, grade: 0.15, model_cost_per_claim: 0.15, time_per_claim: 0.15}`, tolerance `{accuracy: 0.10, grade: 0.15, model_cost_per_claim: 1.0, time_per_claim: 0.25}`, round limit `$0.50`, and improver concurrency `25`. Keep the approval limit in `data/company.json`.
- **Seeding:** version 1 uses `backend/instructions.md`, Luna at low effort, and the lab's first recipe in a new file beside the instructions. The first recipe is also recipe version 1. Add empty settings history, rounds, proposals, grades, and model-call records. Marcus and Priya get `can_approve_over_limit: false`.
- **Free route:** when `MODEL_NAME` is set, seed only that model at effort `default` and price zero. The claim agent and improver use it, the judge is skipped, and claims show as not graded.
- **Evaluation rule:** version scores average only finished whole-set evaluations attached to rounds. Accuracy and grade are compared as differences; cost and time as fractions. A version must meet both objectives, improve at least one measure beyond noise, worsen none beyond tolerance, and have a grade. Otherwise it is rolled back.

## Phase 1 - Sign-in and permissions

Add the sign-in screen, browser session handling, a signed-in header with sign-out, and a reusable signed-in handler context. Replace handler selection in `SignOffForm` with the authenticated handler. Add backend bearer-token verification and role checks. Every page renders only inside a valid session; the UI explains unavailable senior actions before the backend also refuses them.

- [x] Seeded handlers include email and the corrected over-limit permissions.
- [x] Missing, malformed, expired, or wrong-audience tokens are refused; an email with no matching handler is refused.
- [x] Marcus can start a dispatch and evaluation but cannot sign off an over-limit payout, change settings, review a round, or stop a round.
- [x] Dana can sign off; the saved sign-off contains Dana's ID and name with no body-supplied handler ID.
- [x] Dashboard tests cover signed-out, failed sign-in, successful sign-in, header identity, and sign-out.
- [x] End-to-end auth uses a local stand-in that issues asymmetric tokens, serves JWKS, and handles browser CORS.

## Phase 2 - Configuration versions, settings and run attribution

Create the versioned configuration and settings store. Seed version 1 from the current instructions, replace Scoreboard and queue model selectors with the current version, and make the agent build its model from the run's stored version. Add backend `difflib` output for instruction and model or effort changes. Replace the Instructions page with a Configuration page and add the Settings page, including read-only allowed models and the browser-managed light, dark or system appearance setting.

- [x] Dispatch and evaluation runs record the exact configuration version used, including their model and effort.
- [x] Single-claim runs use the current version; round evaluations can explicitly use the version under test.
- [x] The no-scores configuration operation exposes no evaluation scores or handler decisions.
- [x] A new approval limit affects the next decision, while existing decisions and payments retain their recorded limit.
- [x] Settings updates require a senior handler and append who changed which value and when.
- [x] Dashboard tests show the current version, all versions, held-out scores, readable additions and removals, read-only models, senior-only controls, theme persistence, and confirmation dialogs.

## Phase 3 - Explanation judge and scoreboard grades

Add a backend-only judge module using Jev `typesafe/jev-1.13`, OpenRouter's Decisions endpoint, the lab's three questions, a 10-second per-call timeout, no SDK retries, and parallel grading. Read the decisions origin once from `OPENROUTER_DECISIONS_URL`, defaulting to `https://openrouter.ai`, and pass it as `server_url` on each call. Grade during evaluation completion, never during claim execution or ordinary reads.

- [ ] The letter is the highest-probability grade; the numeric grade remains Jev's score rather than a rounded letter.
- [ ] `same_grounds` and `same_section` retain their probabilities and render yes at 0.5 or above.
- [ ] An undecided claim receives F locally without a judge call.
- [ ] A failed judge call or free-model evaluation is not graded and is excluded from the grade average.
- [ ] Judge cost is stored separately from claim-agent cost and shown on evaluations and the Scoreboard.
- [ ] Grading 25 claims in parallel completes within the existing 30-second finish window.
- [ ] Scoreboard tests cover a hand-computed average, omitted ungraded claims, every checks field, and judge cost.
- [ ] A local judge stand-in supports end-to-end tests.

## Phase 4 - Durable improver and round engine

Add `agent/improver.py` as a LangChain `create_agent` on Luna at medium effort, using the current recipe as data and the lab's four tools: `read_results`, `propose_change`, `run_evaluation`, and `propose_recipe`. Disable parallel tool calls and cap improver model calls at 30 per round. Use `HumanInTheLoopMiddleware` for both proposal tools and a dedicated durable saver with one thread per round. Use a separate backend client module so the claim agent's client still cannot reach scores or handler decisions.

`read_results` receives the current configuration and scores, wrong and five weakest right evaluation claims with handler reasons and references and judge checks, earlier rounds, frozen objectives, noise, tolerance, rule, remaining budget, and allowed models. It receives held-out scores only. Validate models before an interrupt so an invalid proposal returns directly to the improver. On approval, create the candidate version; after the three evaluations, apply the keep-or-rollback rule and record the verdict. The improver then proposes a recipe version, shown as a diff.

- [ ] A proposal changes nothing until approved; rejection text returns to the improver and it may propose again.
- [ ] An invalid model or effort returns a tool response without reaching a handler or recording a version.
- [ ] A review or start is refused while a dispatch or evaluation runs, with nothing recorded.
- [ ] A waiting round releases the one-work rule; only one round remains open at a time.
- [ ] A round snapshots its improvement settings, and a later settings change does not alter it.
- [ ] Baseline evaluations fill only the missing whole-set runs needed for one evaluation-set and two held-out runs.
- [ ] Version scores count only whole-set evaluation runs created by rounds.
- [ ] The held-out data boundary test proves the improver view contains held-out scores but no claims, reasons, or references.
- [ ] Hand-computed tests cover keep, rollback by objective, rollback by tolerance, rollback by no improvement, and rollback with no grade.
- [ ] The round estimate uses the highest observed per-claim cost for the model, or the current model scaled by the larger input and output price ratio.
- [ ] Budgets cover improver calls, evaluations, and judge costs; an over-limit evaluation is refused, and a limit reached mid-run stops it with no further claims and status `stopped`.
- [ ] Stopping before a verdict leaves the current version unchanged; stopping after a verdict keeps it.
- [ ] A restart stops active work but preserves a round waiting for approval; its durable thread resumes from the review.
- [ ] A round with no proposal finishes without a tried version.
- [ ] Langfuse puts the round's improver work in one session and tags its evaluation claims with both round and run.
- [ ] Each nested evaluation dispatcher runs in a fresh `contextvars.Context`.

## Phase 5 - Improvement page and dashboard workflow

Build the Improvement page around backend round state, polling without discarding the last successful view. Show stages for baseline evaluations `1-3 of 3`, improver working, change review, candidate evaluations `1-3 of 3`, verdict, recipe review, finished, or stopped. Provide start and stop controls, proposal diffs, model and effort changes, reasons, costs, newest-first round history, before and after held-out scores, the SVG accuracy and grade chart, and recipe versions. Use the shared diff component for both configurations and recipes.

Senior handlers can approve or reject with an optional rejection reason; other handlers see disabled controls and the reason. All high-impact actions use the dashboard's own confirmation dialog. Loading, empty, and error states state the next action, and polling keeps stable dimensions.

- [ ] Dashboard tests cover every round stage, proposal diff, recipe diff, chart, senior gating, approval, rejection reason, start, stop, and confirmation.
- [ ] An end-to-end test signs in, starts a round through the backend, receives a proposal from the service stand-in, approves it through the UI and API, changes a setting, and switches theme.
- [ ] Rounds remain usable at a laptop viewport in both themes without content jumping.

## Phase 6 - Enterprise polish, live checks and documentation

Introduce shared page headers, spacing, tables, buttons, status labels, dialogs, and empty, loading, and error components. Bring the queue, claim detail, run panel, and Scoreboard to the same standard without changing their existing behavior. Right-align numeric table values with units and keep status colors accessible. Reserve layout space during polling. Draw the version chart in SVG with no new library.

- [ ] Every page follows `docs/BRAND.md` in light and dark mode, navigation shows the current page, and existing workflows retain their behavior.
- [ ] Screenshots of every page in both themes are reviewed once by a fresh subagent acting as a senior product designer; resulting findings are fixed.
- [ ] `npm run check` exits 0 with `.env` moved aside and provider, auth, and judge variables unset.
- [ ] After one seed, Supabase sign-in works with the three manually created users and sign-ups disabled.
- [ ] Dana runs two live rounds: reject the first proposal with a reason, approve the next proposal, then approve the remaining reviews. Rounds, scores, verdicts, costs, diffs, and Langfuse sessions appear correctly.
- [ ] The spread and size of version 1's two held-out-run differences are reported beside the noise and tolerance.
- [ ] A live N=25 dispatch records its current version; Marcus cannot sign off its held payout or change settings; Dana can sign it off and payment completes.
- [ ] Live spend on Luna is reported and remains under `$1`.
- [ ] `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md`, `docs/STATUS.md`, and `data/README.md` describe the delivered auth, judge, versions, improver, settings, commands, environment variables, and limits.

## Test Plan

Run targeted Python, Vitest, and Playwright tests after each phase, then the complete `npm run check` in Phase 6. Tests use stub chat models, a stub judge, and a stub auth service; no test calls OpenRouter, Jev, Supabase production, or reads `.env`.

The final Python suite covers auth refusals, permissions, current-version attribution, approval-limit snapshots, diffs, judge grading, score isolation, budget accounting, version keep and rollback, settings snapshots, proposal review, stop and restart behavior, and client boundaries. Dashboard tests cover session gating, configuration and settings pages, round stages, diffs, chart, dialogs, and themes. Playwright covers sign-in, dispatch and evaluation version use, a round proposal review played through the API stand-in, settings, and theme.

## Assumptions

- The current swarm build is complete and is the implementation baseline; no Ed branch is consulted unless implementation gets stuck.
- A Supabase project with three manually created users and sign-ups disabled is a live-acceptance prerequisite. `HANDLER_PASSWORD` is for browser checks only and is not sent to the production dashboard.
- No schema migration is required: `npm run seed` rebuilds the database, resets configurations and recipes to version 1, clears rounds and checkpoints, and is run once before live acceptance.
- The paid Luna and Jev path is the acceptance path. If OpenRouter returns HTTP 402, the deviation is recorded; the free route is for building and automated checks, not live rounds.
- The appearance preference is the only browser-local setting; every other setting is stored by the backend.
