# Running UnderCover

The claims workspace supports the queue, claim evidence, agent activity, read-only instructions, handler sign-off and payment records. Each attempt has a durable graph thread. A signed claim returns to **In progress** until the agent records payment.

## Start the app

From the repository root on macOS or Windows, with Python 3.12 and Node 26 installed:

```sh
uv sync
npm install
npm run seed
npm run dev
```

Open the dashboard at `http://localhost:5173`. The backend listens on `http://127.0.0.1:8000` and the agent service on `http://127.0.0.1:8002`. Stop the development services with Ctrl+C.

`npm run seed` resets the 25 queue claims, decisions, payments, queue progress and checkpoints. Seed once before a fresh run. Preserve the seeded database when testing a restart.

The seed and development commands read the root `.env` file when present. Set `DATABASE_URL` to the Supabase **session pooler** connection string to use the `undercover` schema. With the variable absent, both records and checkpoints use the local `undercover.sqlite3` file. `UNDERCOVER_SQLITE` selects another local file.

For real model calls, set `OPENROUTER_API_KEY`. The default is `openai/gpt-6-luna` with low reasoning effort. The optional `MODEL_NAME` can select `openrouter/free`. Langfuse tracing uses `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL`. The agent and backend addresses can be overridden by setting `UNDERCOVER_AGENT` and `UNDERCOVER_BACKEND` in the calling process.

## Work claims

With the app running, use a second terminal:

| Command | Result |
| --- | --- |
| `uv run -m agent` | Resume an unfinished queue run or work the waiting queue in order. |
| `uv run -m agent CLM-1001` | Recover interrupted work, then work this claim. |
| `uv run -m agent --limit 5` | Work up to five claims. A restarted batch keeps its original limit. |

For an approval over the company limit, open the held claim, select the signing handler and choose **Sign off payout**. The agent resumes from its saved state and records payment with the handler and sign-off time. A committed sign-off survives an unavailable service. Start the service and run the CLI to pick it up.

## Verification

`npm run check` passed with `.env` set aside and provider variables unset. All 39 Python tests passed with 96.46% coverage. All three dashboard tests passed with 91.39% statement coverage. The Playwright sign-off test used ports 5174, 8010 and 8003 for its dashboard, backend and agent stand-in while the development agent was running on 8002. Formatting, lint and type checks also passed.

Supabase inspection confirmed 25 seeded claims and both the product and checkpoint tables in `undercover`. OpenRouter returned HTTP 402 for the default model before the first claim. Its credit endpoint reported no positive paid balance. The live checks used the configured `openrouter/free` model.

In the restart check, the worker was stopped during the first model call on `CLM-1001`. Supabase held three checkpoints on thread `f6d2bf39c56f44e696c613658fa14862`. Restarting the service and reissuing the capped command completed that claim on attempt 1 with one decision. The original queue advanced through all five claims. Four finished, and a provider error returned `CLM-1003` to waiting. The graph now discards malformed tool-call JSON and asks the model to correct it. An offline regression covers that provider response.

After a fresh seed, batch `61486930b8184122a34e16cbbf3bd801` finished all five claims with one decision each and left 20 claims waiting. `CLM-1003` waited for sign-off at $3,750.00 with no payment. Playwright MCP signed it off as Dana Whitfield at 13:08:34 IST and confirmed the amount, signer and sign-off time on the paid claim. Supabase recorded one payment 1.94 seconds after the stored sign-off. The five-second click-to-display check remains open because the timing script ended before it observed **Paid**. Read-only Supabase checks saw at most five Postgres connections across the live runs.

The Langfuse API returned one trace before sign-off and one after it in session `CLM-1003/056b539229594fcebcc58b19ec126b04`.
