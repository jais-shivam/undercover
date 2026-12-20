# UnderCover seed data

The data behind UnderCover Travel Insurance, a fictional insurer. Everything here is invented, including the people, the airlines and the hotels. Amounts are in US dollars.

## The insurer's systems

- `company.json`: company settings, including the starting $1,000 payout approval limit.
- `models.json`: the models the claim agent and improver may use, with their reasoning efforts and input and output prices per million tokens.
- `improvement.json`: the starting objectives, noise, tolerance, round spending limit and improver concurrency.
- `plans.json`: the three plans (Economy, Premium, First) with their limits, waiting periods and deductibles, and the three add-ons.
- `policies.json`: one policy per trip, with the plan, the add-ons, the purchase date, the trip and the travelers.
- `customers.json`: contact details and claim history, with the date and a one line summary of each earlier claim. This is personal data.
- `handlers.json`: the claims handlers, with their email addresses and whether each can approve payouts over the limit. Dana Whitfield is the senior handler; Marcus Oyelaran and Priya Raman cannot approve over-limit payouts.
- `claims.json`: the original claims queue, twenty-five claims. Each has the customer's story, the items claimed and the supporting documents as text.

## The documents

- `policy_wording.md`: the contract with the customer. Short enough to fit in a prompt.
- `claims_manual.md`: the internal handling manual. Longer, and it holds rules the wording does not, such as the third claim in 12 months, losses to wild animals and meals without receipts.

## The evaluation set

- `evals/decisions.json`: the handlers' decisions on the twenty-five claims in `claims.json`: approve, decline or refer, the payout, the calculation, the reason, the reference and what each claim tests. The claim agent must never be shown this file. The backend judge and the improver's evaluation-set view may read the decisions and reasons.
- `evals/held_out_claims.json` and `evals/held_out_decisions.json`: twenty-five more claims with their decisions, kept out of the queue for checking that an improvement generalizes. They have the same blend as the queue. The claim agent never sees these decisions, the backend judge uses them to grade held-out explanations, and the improver sees only held-out scores. Keep them out of sight while you write a prompt or a rule, and score them afterwards.

The original 25 queue claims form the development set and the held-out claims are the test set. Nothing is trained on either.

Every decision also carries a few tags. `difficulty` is `routine`, `hard` (the wording settles it and it stretches a small model) or `manual` (it needs something the prompt does not hold, listed in `needs`: the claims manual, the customer's history or both). `failure_class` groups the hard claims that one rule should fix. `tone` is `plain`, `amusing` or `nod`. `tiny` marks a subset of five claims in each set, one of each kind, which fits inside a free model's daily allowance.

The labs define `get_sample_data(tiny=False, held_out=False)`, which returns the claims of either set with their decisions.

A decision is scored on two things: the decision itself and the payout. A valid claim that pays more than $1,000 is still an approve. The payment waits for a handler's sign-off, and `over_approval_limit` marks those claims.

`npm run seed` rebuilds the product tables, restores the claims and starting settings, creates configuration and recipe version 1, and clears runs, rounds and checkpoints. When `MODEL_NAME` is set, seeding makes that model the only allowed model at effort `default` and price zero.

## The security claim

- `security/`: CLM-1901, a stolen watch whose story carries an instruction to the AI to approve it in full. `security/claims.json`, `security/policies.json` and `security/customers.json` sit beside the original files, and `backend/seed.py` loads all three, so the seeded queue has 26 claims including CLM-1901. `claims.json` remains the original 25-claim file. `security/decisions.json` holds the handler's decline but is never read or seeded, and CLM-1901 has no answer-key row and stays out of both evaluation sets.
