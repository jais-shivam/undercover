import {
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Session } from "@supabase/supabase-js";
import { App } from "./App";
import { AuthContext } from "./authContext";
import type { AuthState } from "./authContext";
import { useAuth } from "./authContext";
import type { Claim, RunDetail } from "./claims";
import { accessToken, setAccessToken } from "./session";

const dana = {
  handler_id: "HND-01",
  name: "Dana Whitfield",
  role: "Senior Claims Handler",
  email: "dana.whitfield@undercover.example",
  can_approve_over_limit: true,
};

function renderApp(overrides: Partial<AuthState> = {}) {
  const state: AuthState = {
    session: { access_token: "token" } as unknown as Session,
    handler: dana,
    loading: false,
    configured: true,
    signIn: vi.fn().mockResolvedValue(undefined),
    signOut: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
  render(
    <AuthContext.Provider value={state}>
      <App />
    </AuthContext.Provider>,
  );
  return state;
}

const base: Claim = {
  claim_id: "CLM-1001",
  claim_type: "baggage",
  amount_claimed: 1450,
  summary: "Lost suitcase",
  story: "The suitcase was lost in transit.",
  status: "waiting_for_sign_off",
  attempts: 1,
  submitted_on: "2026-06-24",
  incident_date: "2026-06-20",
  incident_location: "Rome",
  items: [{ description: "Suitcase", amount: 1450 }],
  documents: [{ name: "Carrier report", content: "Lost in transit." }],
  customer: { name: "Test Traveler", previous_claims: [] },
  policy: {
    policy_id: "POL-1",
    plan: "premium",
    add_ons: [],
    travelers: ["Test Traveler"],
    trip: {
      destination: "Rome",
      departs_on: "2026-06-01",
      returns_on: "2026-06-21",
      trip_cost: 3000,
    },
  },
  decision: {
    outcome: "approve",
    payout: 1300,
    rationale: "The carrier confirmed the loss.",
    policy_section: "Section 10",
  },
  sign_off: null,
  payment: null,
  steps: [
    {
      thread_id: "one",
      message: "Waiting for handler sign-off.",
      at: "2026-07-01T00:00:00Z",
    },
  ],
};

const run: RunDetail = {
  run_id: "run-dispatch",
  kind: "dispatch",
  status: "finished",
  n: 3,
  model: "openai/gpt-6-luna",
  reasoning_effort: "low",
  set_name: null,
  size: null,
  started_at: "2026-07-01T00:00:00Z",
  finished_at: "2026-07-01T00:00:08Z",
  summary: {
    claims: 2,
    approved: 1,
    declined: 0,
    referred: 1,
    waiting_for_sign_off: ["CLM-1001"],
    left_for_handler: [],
    still_in_progress: [],
    total_cost: 0.0123,
    total_seconds: 8.4,
  },
  claims: [
    {
      claim_id: "CLM-1001",
      source_claim_id: null,
      summary: "Lost suitcase",
      status: "waiting_for_sign_off",
      attempts: 1,
      thread_id: "one",
      decision: base.decision,
      cost: 0.01,
      seconds: 4.2,
    },
    {
      claim_id: "CLM-1002",
      source_claim_id: null,
      summary: "Canceled flight",
      status: "decided",
      attempts: 1,
      thread_id: "two",
      decision: null,
      cost: 0.0023,
      seconds: 4.2,
    },
  ],
  total_cost: 0.0123,
  total_seconds: 8.4,
};

const evaluation: RunDetail = {
  ...run,
  run_id: "run-eval",
  kind: "evaluation",
  set_name: "evaluation",
  size: "tiny",
  n: 5,
  decision_accuracy: 0.8,
  accuracy: 0.6,
  cost_of_mistakes: 1510,
  straight_through: 0.8,
  model_cost_per_claim: 0.01,
  time_per_claim: 2,
  run_seconds: 10,
  claims: [
    {
      claim_id: "EVAL-run-eval-CLM-1007",
      source_claim_id: "CLM-1007",
      summary: "Per-item limit",
      status: "decided",
      attempts: 1,
      thread_id: "eval-one",
      decision: {
        outcome: "approve",
        payout: 50,
        rationale: "Within the limit.",
        policy_section: "Section 10",
      },
      cost: 0.01,
      seconds: 2,
      handler: { decision: "approve", payout: 50 },
      agent: { outcome: "approve", payout: 50 },
      right: true,
      mistake_cost: 0,
    },
    {
      claim_id: "EVAL-run-eval-CLM-1021",
      source_claim_id: "CLM-1021",
      summary: "Wrong payout",
      status: "waiting_for_sign_off",
      attempts: 1,
      thread_id: "eval-two",
      decision: {
        outcome: "approve",
        payout: 835,
        rationale: "The device is covered.",
        policy_section: "Section 10",
      },
      cost: 0.01,
      seconds: 2,
      handler: { decision: "approve", payout: 825 },
      agent: { outcome: "approve", payout: 835 },
      right: false,
      mistake_cost: 10,
    },
  ],
};

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("keeps the access token and requires an auth provider", () => {
  setAccessToken("signed-in-token");
  expect(accessToken()).toBe("signed-in-token");
  expect(() => renderHook(() => useAuth())).toThrow(
    "useAuth must be used inside AuthProvider",
  );
});

it("signs off, displays in-progress work, then receives the payment", async () => {
  let claim = structuredClone(base);
  const handler = {
    handler_id: "HND-01",
    name: "Dana Whitfield",
    role: "Senior Claims Handler",
    email: "dana.whitfield@undercover.example",
    can_approve_over_limit: true,
  };
  const signOff = {
    handler_id: handler.handler_id,
    handler: handler.name,
    signed_at: "2026-07-01T00:01:05Z",
  };
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      if (path === "/api/dispatch") return Promise.resolve(json({}, 404));
      if (path === "/api/claims") return Promise.resolve(json([claim]));
      if (path.endsWith("/sign-off")) {
        claim = { ...claim, status: "in_progress", sign_off: signOff };
        return Promise.resolve(json(claim));
      }
      return Promise.resolve(json(claim));
    }),
  );
  renderApp();
  const file = within(await screen.findByRole("article"));
  await file.findByText("The carrier confirmed the loss.");
  expect(file.getByText("Carrier report")).toBeDefined();
  expect(file.getByText("Waiting for handler sign-off.")).toBeDefined();
  fireEvent.click(file.getByRole("button", { name: "Sign off payout" }));
  await file.findByText("In progress");
  expect(file.queryByRole("button", { name: "Sign off payout" })).toBeNull();
  claim = {
    ...claim,
    status: "decided",
    payment: {
      amount: 1300,
      paid_at: "2026-07-01T00:01:07Z",
      sign_off: signOff,
    },
  };
  await file.findByRole("heading", { name: "Paid" }, { timeout: 3000 });
  expect(file.getByText("$1,300.00")).toBeDefined();
  expect(file.getByText("Signed off by Dana Whitfield")).toBeDefined();
});

it("opens a status filter and the read-only instructions", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      const routes: Record<string, unknown> = {
        "/api/claims": [base],
        "/api/dispatch": {},
        "/api/claims/CLM-1001": base,
        "/api/instructions": {
          instructions: "Follow the policy.",
          wording: "Policy wording text",
        },
        "/api/handlers": [],
      };
      if (path === "/api/dispatch") return Promise.resolve(json({}, 404));
      return Promise.resolve(json(routes[path] ?? base));
    }),
  );
  renderApp();
  await screen.findByRole("button", { name: /CLM-1001/ });
  for (const label of [
    /^Waiting 0/,
    /^In progress/,
    /^Waiting for sign-off 1/,
    /^Decided/,
  ])
    expect(screen.getByRole("button", { name: label })).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: /^Decided/ }));
  await screen.findByText("No claims in this queue.");
  fireEvent.click(screen.getByRole("button", { name: "Show all" }));
  await screen.findByRole("heading", { name: "Lost suitcase" });
  fireEvent.click(screen.getByRole("button", { name: "Agent instructions" }));
  await screen.findByText("Follow the policy.");
  fireEvent.click(screen.getByRole("button", { name: "Claims" }));
  await screen.findByRole("heading", { name: "Claims queue" });
});

it("lets a handler retry a failed queue request", async () => {
  let claimsCalls = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      if (path === "/api/dispatch") return Promise.resolve(json({}, 404));
      claimsCalls += 1;
      if (claimsCalls === 1) return Promise.reject(new Error("offline"));
      return Promise.resolve(json([]));
    }),
  );
  renderApp();
  await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No claims in this queue.")).toBeDefined();
});

it("starts a dispatch with N and the model, then shows the run panel", async () => {
  let started = false;
  let payload: unknown;
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      if (path === "/api/claims") return Promise.resolve(json([base]));
      if (path === "/api/claims/CLM-1001") return Promise.resolve(json(base));
      if (path === "/api/handlers") return Promise.resolve(json([]));
      if (path === "/api/dispatches") {
        payload = JSON.parse(init?.body as string);
        started = true;
        return Promise.resolve(
          json({ run_id: run.run_id, claim_ids: ["CLM-1001"] }, 202),
        );
      }
      if (path === "/api/dispatch")
        return Promise.resolve(started ? json(run) : json({}, 404));
      return Promise.resolve(json(base));
    }),
  );
  renderApp();
  fireEvent.change(screen.getByLabelText("Claim agents at once"), {
    target: { value: "5" },
  });
  fireEvent.change(screen.getByLabelText("Model"), {
    target: { value: "openrouter/free" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start dispatch" }));
  await waitFor(() => {
    expect(payload).toEqual({
      n: 5,
      model: "openrouter/free",
      reasoning_effort: "none",
    });
  });
  const panel = within(await screen.findByLabelText("Dispatch run"));
  expect(await panel.findByText("run-dispatch")).toBeDefined();
  expect(panel.getByLabelText("Dispatch summary").textContent).toContain(
    "1 approved",
  );
  expect(panel.getByText("Held: CLM-1001")).toBeDefined();
  expect(panel.getByText("$0.0123")).toBeDefined();
  expect(panel.getAllByText("4.2s")).toHaveLength(2);
});

it("shows an unavailable agent service on the queue page", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      if (path === "/api/claims") return Promise.resolve(json([]));
      if (path === "/api/dispatch") return Promise.resolve(json({}, 404));
      if (path === "/api/dispatches" && init?.method === "POST")
        return Promise.resolve(
          json({ detail: "The agent service is not running" }, 503),
        );
      return Promise.resolve(json([]));
    }),
  );
  renderApp();
  fireEvent.click(screen.getByRole("button", { name: "Start dispatch" }));
  expect(
    await screen.findByText("The agent service is not running"),
  ).toBeDefined();
});

it("starts an evaluation and shows every measure, misses and claim links", async () => {
  let payload: unknown;
  const copy = {
    ...base,
    claim_id: "EVAL-run-eval-CLM-1021",
    source_claim_id: "CLM-1021",
    summary: "Wrong payout",
    decision: evaluation.claims[1].decision,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      if (path === "/api/evaluations" && init?.method === "POST") {
        payload = JSON.parse(init.body as string);
        return Promise.resolve(json({ run_id: "run-new", claim_ids: [] }, 202));
      }
      if (path === "/api/evaluations")
        return Promise.resolve(json([evaluation]));
      if (path === "/api/claims") return Promise.resolve(json([]));
      if (path === "/api/dispatch") return Promise.resolve(json({}, 404));
      if (path === "/api/claims/EVAL-run-eval-CLM-1021")
        return Promise.resolve(json(copy));
      return Promise.resolve(json(base));
    }),
  );
  renderApp();
  fireEvent.click(screen.getByRole("button", { name: "Scoreboard" }));
  await screen.findByText("Decision accuracy");
  fireEvent.change(screen.getByLabelText("Evaluation agents at once"), {
    target: { value: "5" },
  });
  fireEvent.change(screen.getByLabelText("Evaluation set"), {
    target: { value: "held_out" },
  });
  fireEvent.change(screen.getByLabelText("Evaluation size"), {
    target: { value: "tiny" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start evaluation" }));
  await waitFor(() => {
    expect(payload).toEqual({
      n: 5,
      model: "openai/gpt-6-luna",
      reasoning_effort: "low",
      set_name: "held_out",
      size: "tiny",
    });
  });
  expect(screen.getAllByText("80.0%")).toHaveLength(2);
  expect(screen.getByText("$1,510.00")).toBeDefined();
  expect(screen.getByText("Whole run")).toBeDefined();
  const miss = screen.getByText("Miss").closest("tr");
  expect(miss?.className).toBe("miss");
  fireEvent.click(
    screen.getByRole("button", { name: "EVAL-run-eval-CLM-1021" }),
  );
  await screen.findByRole("heading", { name: "Claims queue" });
  expect(await screen.findByText(/This is an evaluation copy/)).toBeDefined();
  expect(screen.queryByRole("button", { name: "Sign off payout" })).toBeNull();
});

it("submits a successful sign-in", async () => {
  const signIn = vi.fn().mockResolvedValue(undefined);
  renderApp({ session: null, handler: null, signIn });
  fireEvent.change(screen.getByLabelText("Email address"), {
    target: { value: "dana.whitfield@undercover.example" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "correct" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await waitFor(() => {
    expect(signIn).toHaveBeenCalledWith(
      "dana.whitfield@undercover.example",
      "correct",
    );
  });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("reports a failed sign-in", async () => {
  const signIn = vi.fn().mockRejectedValue(new Error("Invalid credentials"));
  const state = renderApp({ session: null, handler: null, signIn });
  fireEvent.change(screen.getByLabelText("Email address"), {
    target: { value: "dana.whitfield@undercover.example" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "wrong" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await waitFor(() => {
    expect(signIn).toHaveBeenCalledWith(
      "dana.whitfield@undercover.example",
      "wrong",
    );
  });
  expect(await screen.findByText("Invalid credentials")).toBeDefined();
  expect(screen.getByLabelText("Email address")).toBeDefined();
  expect(state.signOut).not.toHaveBeenCalled();
});

it("shows the signed-in handler and signs out", async () => {
  const state = renderApp();
  expect(await screen.findByText("Dana Whitfield")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  await waitFor(() => {
    expect(state.signOut).toHaveBeenCalled();
  });
});

it("explains that a non-senior handler cannot sign off a held payout", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      if (path === "/api/dispatch") return Promise.resolve(json({}, 404));
      if (path === "/api/claims") return Promise.resolve(json([base]));
      return Promise.resolve(json(base));
    }),
  );
  renderApp({
    handler: {
      handler_id: "HND-02",
      name: "Marcus Oyelaran",
      role: "Claims Handler",
      email: "marcus.oyelaran@undercover.example",
      can_approve_over_limit: false,
    },
  });
  expect(
    await screen.findByText(/Only a handler authorized to approve/),
  ).toBeDefined();
  expect(screen.queryByRole("button", { name: "Sign off payout" })).toBeNull();
});
