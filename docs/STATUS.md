# Status

The backend calculates payouts from the customer's policy, the plan and company settings. The agent calls the calculator through the API, and its Langfuse session follows the claim and thread. The payout and tracing tests pass with a stub model.

SQLAlchemy Core stores the claims queue, reference records, attempts, steps and payment records in SQLite or Supabase. Run `npm run seed` to initialize the configured database. SQLite integration tests cover duplicate decisions, concurrent payment retries and the handler sign-off boundary.

Supabase inspection confirmed 25 waiting claims and the business and checkpoint tables in `undercover`. The synchronous claim graph now pauses, resumes and pays using a stable thread. All 26 Python tests passed, including the 30-call limit across a restart.

The agent service owns queue runs and resumes. The CLI supports the full queue, a single claim ID, and `--limit 5`. The 35 Python tests include a crash after a committed write, an offline sign-off, and concurrent callbacks and recovery.
