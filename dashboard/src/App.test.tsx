import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Claim } from "./claims";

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
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("signs off, displays in-progress work, then receives the payment", async () => {
  let claim = structuredClone(base);
  const handler = {
    handler_id: "HND-01",
    name: "Dana Whitfield",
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
      let data: unknown = claim;
      if (path === "/api/claims") data = [claim];
      if (path === "/api/handlers") data = [handler];
      if (path.endsWith("/sign-off")) {
        claim = { ...claim, status: "in_progress", sign_off: signOff };
        data = claim;
      }
      return Promise.resolve(Response.json(data));
    }),
  );
  render(<App />);
  const file = within(await screen.findByRole("article"));
  await file.findByText("The carrier confirmed the loss.");
  expect(file.getByText("Carrier report")).toBeDefined();
  expect(file.getByText("Waiting for handler sign-off.")).toBeDefined();
  const select = file.getByLabelText("Signing handler");
  await file.findByRole("option", { name: "Dana Whitfield" });
  fireEvent.change(select, { target: { value: "HND-01" } });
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
  expect(
    file
      .getByText("Signed off by Dana Whitfield")
      .parentElement?.querySelector("time")?.dateTime,
  ).toBe(signOff.signed_at);
});

it("opens a status filter and the read-only instructions", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      const routes: Record<string, unknown> = {
        "/api/claims": [base],
        "/api/instructions": {
          instructions: "Follow the policy.",
          wording: "Policy wording text",
        },
        "/api/handlers": [],
      };
      return Promise.resolve(Response.json(routes[path] ?? base));
    }),
  );
  render(<App />);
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
  const fetcher = vi
    .fn()
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue(Response.json([]));
  vi.stubGlobal("fetch", fetcher);
  render(<App />);
  await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No claims in this queue.")).toBeDefined();
});
