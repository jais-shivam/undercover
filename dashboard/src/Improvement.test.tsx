import {
  act,
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RoundRecord } from "./claims";
import {
  json,
  marcus,
  mockOverview,
  overview,
  proposal,
  renderImprovement,
  round,
  run,
  unscoredVersion,
} from "./improvementTestFixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const stages: readonly [string, Partial<RoundRecord>, string][] = [
  [
    "baseline",
    { stage: "baseline", status: "running", runs: [run({ version_id: 1 })] },
    "Baseline evaluations 1 of 3",
  ],
  [
    "improver",
    { stage: "improver", status: "running" },
    "Improver working · recipe version 1",
  ],
  [
    "change review",
    {
      stage: "change_review",
      status: "waiting",
      proposals: [proposal()],
      proposal: proposal(),
    },
    "Change waiting for review",
  ],
  [
    "candidate",
    {
      stage: "candidate",
      status: "running",
      version_id: 2,
      runs: [
        run({ run_id: "r1", version_id: 2 }),
        run({ run_id: "r2", version_id: 2, status: "running" }),
      ],
    },
    "Candidate evaluations 2 of 3",
  ],
  [
    "verdict",
    { stage: "verdict", status: "running", version_id: 2, verdict: "kept" },
    "Verdict · Kept",
  ],
  [
    "recipe review",
    { stage: "recipe_review", status: "waiting" },
    "Recipe waiting for review",
  ],
  [
    "finished",
    { stage: "finished", status: "finished", verdict: "rolled_back" },
    "Finished · Rolled back",
  ],
  [
    "stopped",
    {
      stage: "stopped",
      status: "stopped",
      why: "Stopped by Dana Whitfield.",
    },
    "Stopped",
  ],
];

describe("Improvement round stages", () => {
  for (const [label, overrides, expected] of stages) {
    it("shows the " + label + " stage", async () => {
      mockOverview(overview([round(overrides)]));
      renderImprovement();
      expect((await screen.findAllByText(expected)).length).toBeGreaterThan(0);
    });
  }
});

it("shows a configuration proposal diff and approves after confirmation", async () => {
  const pending = proposal();
  const current = round({
    stage: "change_review",
    status: "waiting",
    proposals: [pending],
    proposal: pending,
  });
  const data = overview([current]);
  let body: unknown;
  const fetchMock = vi.fn((path: string, init?: RequestInit) => {
    if (path === "/api/rounds/round-1/review" && init?.method === "POST") {
      body = JSON.parse(init.body as string);
      return Promise.resolve(json(current));
    }
    return Promise.resolve(json(data));
  });
  vi.stubGlobal("fetch", fetchMock);
  const { container } = renderImprovement();
  await screen.findByText("Review the configuration change");
  expect(screen.getByText("Add a rule for delayed baggage.")).toBeDefined();
  expect(screen.getByText("Use the old rule.")).toBeDefined();
  expect(container.querySelector(".diff-summary")?.textContent).toContain(
    "google/gemini-3.5-flash-lite",
  );
  expect(container.querySelector(".diff-summary")?.textContent).toContain(
    "reasoning effort low to medium",
  );
  fireEvent.click(screen.getByRole("button", { name: "Approve proposal" }));
  const dialog = screen.getByRole("dialog");
  expect(
    within(dialog).getByText("Approve this configuration change?"),
  ).toBeDefined();
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Confirm approval" }),
  );
  await waitFor(() => {
    expect(body).toEqual({
      proposal_id: "proposal-1",
      decision: "approve",
      reason: "",
    });
  });
});

it("sends an optional rejection reason after confirmation", async () => {
  const pending = proposal();
  const current = round({
    stage: "change_review",
    status: "waiting",
    proposals: [pending],
    proposal: pending,
  });
  const data = overview([current]);
  let body: unknown;
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      if (path === "/api/rounds/round-1/review" && init?.method === "POST") {
        body = JSON.parse(init.body as string);
        return Promise.resolve(json(current));
      }
      return Promise.resolve(json(data));
    }),
  );
  renderImprovement();
  await screen.findByText("Review the configuration change");
  fireEvent.change(screen.getByLabelText("Rejection reason (optional)"), {
    target: { value: "The rule is too broad." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Reject proposal" }));
  const dialog = screen.getByRole("dialog");
  expect(
    within(dialog).getByText(
      "The reason returns to the improver: The rule is too broad.",
    ),
  ).toBeDefined();
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Confirm rejection" }),
  );
  await waitFor(() => {
    expect(body).toEqual({
      proposal_id: "proposal-1",
      decision: "reject",
      reason: "The rule is too broad.",
    });
  });
});

it("disables stop and review controls for a non-senior handler", async () => {
  const pending = proposal();
  const current = round({
    stage: "change_review",
    status: "waiting",
    proposals: [pending],
    proposal: pending,
  });
  mockOverview(overview([current]));
  renderImprovement(marcus);
  expect(
    await screen.findByText(
      "Only a senior handler can start or stop an improvement round.",
    ),
  ).toBeDefined();
  expect(screen.getByRole("button", { name: "Stop round" })).toHaveProperty(
    "disabled",
    true,
  );
  expect(
    screen.getByRole("button", { name: "Approve proposal" }),
  ).toHaveProperty("disabled", true);
  expect(
    screen.getByRole("button", { name: "Reject proposal" }),
  ).toHaveProperty("disabled", true);
  expect(screen.getByLabelText("Rejection reason (optional)")).toHaveProperty(
    "disabled",
    true,
  );
});

it("disables start for a non-senior handler when no round is open", async () => {
  mockOverview(overview([]));
  renderImprovement(marcus);
  await screen.findByText("No improvement rounds yet");
  expect(
    screen.getByRole("button", { name: "Start improvement round" }),
  ).toHaveProperty("disabled", true);
  expect(
    screen.getByText("Ask a senior handler to start the first round."),
  ).toBeDefined();
});

it("starts and stops a round only after confirmation", async () => {
  const empty = overview([]);
  const fetchMock = vi.fn((path: string, init?: RequestInit) => {
    if (path === "/api/rounds" && init?.method === "POST")
      return Promise.resolve(json(round(), 202));
    return Promise.resolve(json(empty));
  });
  vi.stubGlobal("fetch", fetchMock);
  renderImprovement();
  await screen.findByText("No improvement rounds yet");
  fireEvent.click(
    screen.getByRole("button", { name: "Start improvement round" }),
  );
  let dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("Start an improvement round?")).toBeDefined();
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Confirm start" }),
  );
  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/rounds",
      expect.objectContaining({ method: "POST" }),
    );
  });
  cleanup();
  const open = overview([round({ status: "running", stage: "baseline" })]);
  const stopMock = vi.fn((path: string, init?: RequestInit) => {
    if (path === "/api/rounds/round-1/stop" && init?.method === "POST")
      return Promise.resolve(json(round({ status: "stopped" })));
    return Promise.resolve(json(open));
  });
  vi.stubGlobal("fetch", stopMock);
  renderImprovement();
  await screen.findAllByText("Baseline evaluations 1 of 3");
  fireEvent.click(screen.getByRole("button", { name: "Stop round" }));
  dialog = screen.getByRole("dialog");
  expect(
    within(dialog).getByText("Stop this improvement round?"),
  ).toBeDefined();
  fireEvent.click(within(dialog).getByRole("button", { name: "Confirm stop" }));
  await waitFor(() => {
    expect(stopMock).toHaveBeenCalledWith(
      "/api/rounds/round-1/stop",
      expect.objectContaining({ method: "POST" }),
    );
  });
});

it("keeps the last successful view when polling fails", async () => {
  vi.useFakeTimers();
  let calls = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      calls += 1;
      if (calls === 1)
        return Promise.resolve(
          json(
            overview([
              round({ stage: "finished", status: "finished", verdict: "kept" }),
            ]),
          ),
        );
      return Promise.reject(new Error("offline"));
    }),
  );
  renderImprovement();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
  expect(screen.getAllByText("Finished · Kept").length).toBeGreaterThan(0);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2000);
  });
  expect(
    screen.getByText(/Unable to refresh improvement rounds/),
  ).toBeDefined();
  expect(screen.getAllByText("Finished · Kept").length).toBeGreaterThan(0);
});

it("shows loading, error, and empty states with a next action", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise(() => undefined)),
  );
  const loading = renderImprovement();
  expect(screen.getByText("Loading improvement rounds…")).toBeDefined();
  loading.unmount();

  let calls = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      calls += 1;
      return Promise.reject(new Error("offline"));
    }),
  );
  renderImprovement();
  expect(
    await screen.findByText("Unable to load improvement rounds"),
  ).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => {
    expect(calls).toBeGreaterThan(1);
  });
  cleanup();

  mockOverview(overview([], { versions: [unscoredVersion(1)] }));
  renderImprovement();
  expect(await screen.findByText("No improvement rounds yet")).toBeDefined();
  expect(
    screen.getByText(/No held-out scores yet. Start a round/),
  ).toBeDefined();
});
