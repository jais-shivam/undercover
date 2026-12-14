import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Session } from "@supabase/supabase-js";
import { App } from "./App";
import { AuthContext } from "./authContext";
import type { AuthState } from "./authContext";

const dana = {
  handler_id: "HND-01",
  name: "Dana Whitfield",
  role: "Senior Claims Handler",
  email: "dana.whitfield@undercover.example",
  can_approve_over_limit: true,
};

const settings = {
  values: {
    payout_approval_limit: 1000,
    objectives: { accuracy: 0.6, grade: 1 },
    noise: {
      accuracy: 0.1,
      grade: 0.15,
      model_cost_per_claim: 0.15,
      time_per_claim: 0.15,
    },
    tolerance: {
      accuracy: 0.1,
      grade: 0.15,
      model_cost_per_claim: 1,
      time_per_claim: 0.25,
    },
    round_limit: 0.5,
    improver_concurrency: 25,
  },
  models: [
    {
      model: "openai/gpt-6-luna",
      reasoning_efforts: ["none", "low", "medium"],
      input_price_per_million: 0.1,
      output_price_per_million: 0.5,
    },
  ],
  history: [
    {
      id: 1,
      key: "payout_approval_limit",
      old_value: 1000,
      new_value: 1500,
      changed_by: "Dana Whitfield",
      changed_at: "2026-07-01T00:00:00Z",
    },
  ],
};

function renderApp(handler = dana) {
  const state: AuthState = {
    session: { access_token: "token" } as unknown as Session,
    handler,
    loading: false,
    configured: true,
    signIn: vi.fn().mockResolvedValue(undefined),
    signOut: vi.fn().mockResolvedValue(undefined),
  };
  render(
    <AuthContext.Provider value={state}>
      <App />
    </AuthContext.Provider>,
  );
  return state;
}

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  delete document.documentElement.dataset.theme;
});

it("shows configuration versions, changes and held-out scores", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve(
        json({
          current_version: 2,
          versions: [
            {
              version: 2,
              instructions: "Use the manual.\nCheck the delay.",
              model: "google/gemini-3.5-flash-lite",
              reasoning_effort: "minimal",
              reason: "More accurate on delays.",
              proposed_by: "Improver",
              approved_by: "Dana Whitfield",
              created_at: "2026-07-01T00:00:00Z",
              approved_at: "2026-07-01T00:01:00Z",
              changes: {
                instructions: [
                  { kind: "added", text: "Check the delay." },
                  { kind: "removed", text: "Use the policy." },
                ],
                model: {
                  from: "openai/gpt-6-luna",
                  to: "google/gemini-3.5-flash-lite",
                },
                reasoning_effort: { from: "low", to: "minimal" },
              },
              scores: {
                evaluation: {
                  runs: 1,
                  decision_accuracy: 0.8,
                  accuracy: 0.7,
                  cost_of_mistakes: 100,
                  straight_through: 0.9,
                  model_cost_per_claim: 0.01,
                  time_per_claim: 2,
                  grade: 2.1,
                },
                held_out: {
                  runs: 2,
                  decision_accuracy: 0.75,
                  accuracy: 0.65,
                  cost_of_mistakes: 200,
                  straight_through: 0.8,
                  model_cost_per_claim: 0.02,
                  time_per_claim: 3,
                  grade: 1.8,
                },
              },
            },
            {
              version: 1,
              instructions: "Use the policy.",
              model: "openai/gpt-6-luna",
              reasoning_effort: "low",
              reason: "The claim agent as delivered.",
              proposed_by: "UnderCover",
              approved_by: "UnderCover",
              created_at: "2026-06-01T00:00:00Z",
              approved_at: "2026-06-01T00:00:00Z",
              changes: null,
              scores: {
                evaluation: {
                  runs: 0,
                  decision_accuracy: null,
                  accuracy: null,
                  cost_of_mistakes: null,
                  straight_through: null,
                  model_cost_per_claim: null,
                  time_per_claim: null,
                  grade: null,
                },
                held_out: {
                  runs: 0,
                  decision_accuracy: null,
                  accuracy: null,
                  cost_of_mistakes: null,
                  straight_through: null,
                  model_cost_per_claim: null,
                  time_per_claim: null,
                  grade: null,
                },
              },
            },
          ],
        }),
      ),
    ),
  );
  renderApp();
  fireEvent.click(screen.getByRole("button", { name: "Configuration" }));
  expect(await screen.findByText("Version 2")).toBeDefined();
  expect(screen.getAllByText("Current")).toHaveLength(1);
  expect(screen.getByText("More accurate on delays.")).toBeDefined();
  expect(screen.getByText("Check the delay.")).toBeDefined();
  expect(screen.getAllByText("Use the policy.")).toHaveLength(2);
  expect(screen.getByText(/65.0% accuracy/)).toBeDefined();
  expect(screen.getAllByText(/no whole-set evaluations/)).toHaveLength(2);
});

it("saves settings after confirmation and persists the theme", async () => {
  let sent: unknown;
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      if (path === "/api/settings" && init?.method === "PUT") {
        sent = JSON.parse(init.body as string);
        return Promise.resolve(json({ ...settings, history: [] }));
      }
      return Promise.resolve(json(settings));
    }),
  );
  renderApp();
  fireEvent.click(screen.getByRole("button", { name: "Settings" }));
  expect(
    await screen.findByRole("heading", { name: "Models allowed" }),
  ).toBeDefined();
  expect(screen.getAllByText("Dana Whitfield").length).toBeGreaterThan(0);
  fireEvent.change(screen.getByLabelText("Payout approval limit"), {
    target: { value: "1500" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
  expect(screen.getByRole("dialog")).toBeDefined();
  expect(screen.getByText(/\$1,500\.00/)).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Confirm save" }));
  await waitFor(() => {
    expect(sent).toMatchObject({ payout_approval_limit: 1500 });
  });
  fireEvent.change(screen.getByLabelText("Theme"), {
    target: { value: "dark" },
  });
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(localStorage.getItem("undercover-theme")).toBe("dark");
  fireEvent.change(screen.getByLabelText("Theme"), {
    target: { value: "system" },
  });
  expect(document.documentElement.dataset.theme).toBeUndefined();
});

it("disables settings controls for a non-senior handler", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(json(settings))),
  );
  renderApp({ ...dana, can_approve_over_limit: false });
  fireEvent.click(screen.getByRole("button", { name: "Settings" }));
  expect(
    await screen.findByText(/Only a senior handler can change these settings/),
  ).toBeDefined();
  expect(screen.getByLabelText("Payout approval limit")).toHaveProperty(
    "disabled",
    true,
  );
  expect(screen.getByRole("button", { name: "Save settings" })).toHaveProperty(
    "disabled",
    true,
  );
});
