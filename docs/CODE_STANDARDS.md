# Code standards

1. Keep it simple, do not overcomplicate.
2. Comments only when necessary.
3. Be concise: a short README and no emojis.
4. IMPORTANT: avoid overly defensive code. Handle exceptions only when necessary.
5. Use uv: ALWAYS `uv run`, NEVER `python3`.
6. TypeScript: strict mode, never `any`.
7. Tests never call a model, the judge or Supabase Auth. Use stubs for every model, judge and auth path, and never read `.env` in tests.
8. Every API operation has a unique `operation_id`, a one-line docstring and required inputs.
9. A claim keeps its own thread, never a shared dispatcher thread or a subgraph.
10. Each claim gets its own durable saver. Share the process's connections through a bounded pool rather than opening one connection per claim.
11. Decisions and payments are idempotent. A replay returns what is already recorded, and a different decision is refused.
12. The dispatcher selects claims in code, with no model, and fans out with LangGraph `Send`.
13. Dispatch, evaluation and round runs are created, read and finished through the backend only. The claim agent gets no tool for starting a run or reading scores; the improver uses its own backend client. The dashboard uses Supabase Auth only for signing in and holding the session.
14. The answer key stays out of claim operations and the agent's context. Evaluations resolve it only when scoring through the backend.
15. Everything must work on Windows: write `package.json` scripts as `uv run` commands or `.mjs` files.
