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

The agent saves each step as it works the queue. It pays an approval at or below the company limit. Above the limit, it keeps the decision and waits for a handler to sign off. Sign-off puts the claim back in progress. The agent then records the payment with the handler and sign-off time. A stopped run continues on the same thread and attempt when the agent next runs.

A handler starts a dispatch from the queue page with up to 25 claim agents working at once. A model-free dispatcher selects every waiting and in-progress claim, oldest submitted first, and records the run's claims, model cost and work time. Only one dispatch or evaluation runs at a time. A claim held for sign-off waits without stopping the others, and no claim is ever decided or paid twice.

On the Scoreboard, a handler runs an evaluation against either labelled set from `data/evals/`, whole or its five `tiny` claims. An evaluation works isolated copies through the same claim agent, so it never changes the queue and its copies cannot be signed off. The scoreboard compares the agent with the handlers' decisions and reports accuracy, mistake cost, straight-through rate, cost per claim and time per claim.

Our goal is to handle claims straight through, as accurately as our handlers do.

## What the team needs to see

- The queue, with where each claim stands: waiting, in progress, waiting for sign-off or decided.
- Each claim in full, with the agent's decision and its reasons.
- What the agent is doing on a claim while it works, step by step.
- The agent's instructions, read only.
- The current dispatch's claims, statuses, model cost and work time, with a summary when it finishes.
- Evaluations, newest first, with every measure and each agent decision beside the handler's.

## Rules

- A payout over $1,000 needs a handler's sign-off. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- Decisions follow the policy wording.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The agent must never see them.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, the plans, the handlers, the policy wording and the claims manual. The held-out claims in `data/evals/` are for checking the agent later and stay out of the queue.

## Not for now

- The claims manual. For the pilot, the agent works from the policy wording alone.
- No sign-in. Everyone who uses the screens sees everything.
- No real payments.
- No messages to customers.
