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

The agent saves each step as it works the queue. It pays an approval at or below the approval limit. Above the limit, it keeps the decision and waits for a handler to sign off. Sign-off puts the claim back in progress. The agent then records the payment with the handler and sign-off time. A stopped run continues on the same thread and attempt when the agent next runs.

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
- What the agent is doing on a claim while it works, step by step.
- The agent's configuration, read only: the current version, every version, what changed, and its held-out scores.
- The current dispatch's claims, statuses, model cost and work time, with a summary when it finishes.
- Evaluations, newest first, with every measure, average grade and judge cost, and each agent decision beside the handler's, with grades and checks.
- Improvement rounds, newest first, with the current stage, proposal and recipe diffs, reasons, costs, held-out trend, recipe versions and verdicts.
- The platform's settings and allowed models, with who changed each setting and when.

## Rules

- A payout over the approval limit needs a handler's sign-off. The limit starts at $1,000 and can be changed in Settings; a new limit applies to decisions recorded after it. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- Decisions follow the policy wording.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The claim agent must never see them. The improver may read evaluation-set decisions and reasons to propose changes; nothing in the agent reads held-out decision details, and the improver sees only held-out scores. The judge runs in the backend.
- Handlers sign in with their UnderCover account. Every page needs a signed-in handler, and the header shows who is signed in with a way to sign out. Dana Whitfield can sign off payouts over the limit, change settings and start, stop or review improvement rounds. Marcus Oyelaran and Priya Raman cannot take those senior actions, and the backend refuses them.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, policies, customers, plans, handlers, policy wording, claims manual, allowed models and improvement settings. The handlers' decisions for the queue and held-out claims are in `data/evals/` for grading and improvement, and the held-out claims stay out of the queue.

## Not for now

- The claims manual. For the pilot, the agent works from the policy wording alone.
- No self-service sign-up.
- No real payments.
- No messages to customers.
