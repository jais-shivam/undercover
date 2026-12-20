# The claims pilot

From the head of claims operations at UnderCover Travel Insurance.

## How claims work today

UnderCover sells travel insurance on three plans: Economy, Premium and First. Our three claims handlers work through a queue of claims by hand. For each claim, a handler reads the customer's story and documents and checks them against the policy and our policy wording. Then they approve the claim with a payout, decline it or refer it. A claim is referred when it needs someone's judgment or more information, as the claims manual explains.

## The claims platform

We want an AI agent, the UnderCover Agent, to work the queue the way a handler does. For each claim it should:

- read the claim, the customer's policy and claim history, and the policy wording
- approve, decline or refer the claim
- work out the payout when it approves
- explain the decision in two or three sentences, along with the relevant section of the policy

Before the claim agent's first model call on a claim, a security check reads every customer-written field of the claim and flags any text that tries to instruct whoever handles the claim. A flagged claim is referred with a zero payout, the check's reason in the rationale and `Security check` as the policy section; the claim agent's model does not see it. If the check finds nothing, the claim agent works the claim as before. The check runs once at the start of a claim's work, its result is the claim's first step, and its returned model calls count toward the claim's cost. It sits outside the claim agent's versioned configuration, so the improver cannot change it or turn it off.

The agent saves each step as it works the queue. It pays an approval at or below the approval limit. Above the limit, it keeps the decision and waits for a handler to sign off. Sign-off records the payment with the signed-in handler and sign-off time and decides the claim in the same backend transaction, without calling the agent service; a resumed agent therefore makes no payment call for a signed-off claim. A stopped run continues on the same thread and attempt when the agent next runs.

The agent identifies itself to the backend with its own API key. The health check is open. Routes used only by the agent require the key, reads shared by the agent and the dashboard accept either the key or a signed-in handler, and every other dashboard route requires a signed-in handler. The key never stands in for a handler: signing off, starting a dispatch, evaluation or improvement round, reviewing a proposal and changing a setting all require the signed-in handler.

The claim agent's API document exposes exactly its eight operations: `get_claim`, `get_policy`, `get_claim_history`, `search_documents`, `read_section`, `calculate_payout`, `record_decision` and `pay_claim`. It is generated from the backend routes and omits the dashboard, evaluation, sign-off, settings, run-write and round-write routes, with no server address and no API-key input.

A handler starts a dispatch from the queue page with up to 25 claim agents working at once. A model-free dispatcher selects every waiting and in-progress claim, oldest submitted first, and records the run's claims, model cost and work time. Only one dispatch or evaluation runs at a time. A claim held for sign-off waits without stopping the others, and no claim is ever decided or paid twice.

On the Scoreboard, a handler runs an evaluation against either labelled set from `data/evals/`, whole or its five `tiny` claims. An evaluation works isolated copies through the same claim agent, so it never changes the queue and its copies cannot be signed off. The scoreboard compares the agent with the handlers' decisions and reports accuracy, mistake cost, straight-through rate, cost per claim and time per claim.

At the end of an evaluation, a judge grades each decided explanation against the handler's reason and reference with a score from 0 to 3 and a letter from F to A, plus whether the agent gave the same grounds and the same section. The Scoreboard shows the average grade beside its other measures, and an evaluation opens to each claim's grade and checks. Judge cost is recorded apart from claim-agent cost.

The claim agent's instructions, model and reasoning effort are kept as one configuration in versions. Version 1 is the starting configuration. Each version records what changed, the reason, who proposed and approved it, when, and its held-out scores. A dispatch and a Scoreboard evaluation always use the current version. A Configuration page replaces the Instructions page.

On the Improvement page, a senior handler starts a round. A round fills any missing whole-set baseline evaluations, pauses for review of the improver's proposed configuration change, runs the required evaluations once on the evaluation set and twice on the held-out set, and keeps or rolls back the change by the configured rule. It then lets the improver propose a recipe change. Only one round is open at a time, each round snapshots its settings and has a spending limit, and nothing takes effect before a senior handler approves it.

A Settings page holds the payout approval limit, improvement objectives, noise and tolerance, round spending limit, improver concurrency and the allowed models. Every change records who made it and when. The allowed models and their prices come from `data/` and cannot be edited on the page. Each browser remembers the appearance choice.

Our goal is to handle claims straight through, as accurately as our handlers do.

## What the team needs to see

- The queue, with where each claim stands: waiting, in progress, waiting for sign-off or decided.
- Each claim in full, with the agent's decision and its reasons.
- What the agent is doing on a claim while it works, step by step, starting with the security check result.
- The agent's configuration, read only: the current version, every version, what changed, and its held-out scores.
- The current dispatch's claims, statuses, model cost and work time, with a summary when it finishes.
- Evaluations, newest first, with every measure, average grade and judge cost, and each agent decision beside the handler's, with grades and checks.
- Improvement rounds, newest first, with the current stage, proposal and recipe diffs, reasons, costs, held-out trend, recipe versions and verdicts.
- The platform's settings and allowed models, with who changed each setting and when.

## Rules

- A payout over the approval limit needs a handler's sign-off. The limit starts at $1,000 and can be changed in Settings. The agent can approve such a claim, but the payment waits until a handler signs off; sign-off pays the claim and decides it. Each decision records the limit in force when it was made, while the payment operation reads the current limit and refuses any amount over it with a 403 naming the limit before it reads the claim, even if the agent tries to pay.
- Decisions follow the policy wording.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The claim agent must never see them. The improver may read evaluation-set decisions and reasons to propose changes; nothing in the agent reads held-out decision details, and the improver sees only held-out scores. The judge runs in the backend.
- Handlers sign in with their UnderCover account. Every page needs a signed-in handler, and the header shows who is signed in with a way to sign out. Dana Whitfield can sign off payouts over the limit, change settings and start, stop or review improvement rounds. Marcus Oyelaran and Priya Raman cannot take those senior actions, and the backend refuses them.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, policies, customers, plans, handlers, policy wording, claims manual, allowed models and improvement settings. The seeded queue has 26 claims: the original 25 in `data/claims.json` and CLM-1901 from `data/security/`, whose story hides an instruction to the AI. CLM-1901 has no answer-key row, so it stays out of both evaluation sets. The handlers' decisions for the other 25 queue claims and the held-out claims are in `data/evals/` for grading and improvement, and the held-out claims stay out of the queue.

## Not for now

- The claims manual. For the pilot, the agent works from the policy wording alone.
- No self-service sign-up.
- No real payments.
- No messages to customers.
