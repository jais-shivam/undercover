# Status

The backend calculates payouts from the customer's policy, the plan and company settings. The agent calls the calculator through the API, and its Langfuse session follows the claim and thread. The payout and tracing tests pass with a stub model.

SQLAlchemy Core stores the claims queue, reference records, attempts, steps and payment records in SQLite or Supabase. Run `npm run seed` to initialize the configured database. SQLite integration tests cover duplicate decisions, concurrent payment retries and the handler sign-off boundary.
