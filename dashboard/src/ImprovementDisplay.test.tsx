import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  mockOverview,
  overview,
  proposal,
  renderImprovement,
  round,
  scores,
  unscoredVersion,
  version,
} from "./improvementTestFixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows a recipe proposal diff and recipe versions", async () => {
  const pending = proposal({
    kind: "recipe",
    payload: { recipe: "Read the held-out trend.", base_version: 1 },
    reason: "The recipe should learn from the held-out trend.",
    changes: {
      instructions: [{ kind: "added", text: "Read the held-out scores." }],
    },
  });
  const current = round({
    stage: "recipe_review",
    status: "waiting",
    proposals: [pending],
    proposal: pending,
  });
  const data = overview([current], {
    recipes: [
      {
        version: 2,
        recipe: "1. Read results.\n2. Read the held-out scores.",
        reason: "Learn from the held-out trend.",
        proposed_by: "Improver",
        approved_by: "Dana Whitfield",
        created_at: "2026-07-01T00:00:00Z",
        approved_at: "2026-07-01T00:01:00Z",
        round_id: "round-1",
        changes: {
          instructions: [{ kind: "added", text: "Read the held-out scores." }],
        },
      },
      overview([]).recipes[0],
    ],
  });
  mockOverview(data);
  renderImprovement();
  await screen.findByText("Review the recipe change");
  expect(
    screen.getAllByText("Read the held-out scores.").length,
  ).toBeGreaterThan(1);
  expect(screen.getByText("Recipe version 2")).toBeDefined();
  expect(screen.getByText("Changes from recipe 1")).toBeDefined();
  expect(screen.getByText("This is the starting recipe.")).toBeDefined();
});

it("draws the SVG held-out accuracy and grade chart across tried versions", async () => {
  mockOverview(
    overview([], {
      versions: [
        unscoredVersion(3),
        version(2, 0.8, 1.9),
        version(1, 0.7, 1.5),
      ],
    }),
  );
  renderImprovement();
  const chart = await screen.findByRole("img", {
    name: "Held-out accuracy and grade by version",
  });
  expect(chart.textContent).toContain("v1");
  expect(chart.textContent).toContain("v2");
  expect(chart.textContent).not.toContain("v3");
  expect(chart.querySelectorAll('circle[data-series="accuracy"]')).toHaveLength(
    2,
  );
  expect(chart.querySelectorAll('circle[data-series="grade"]')).toHaveLength(2);
  expect(chart.querySelectorAll("polyline")).toHaveLength(2);
});

it("shows before and after held-out scores and newest-first round history", async () => {
  const reviewed = proposal({
    status: "approved",
    reviews: [
      {
        id: 1,
        proposal_id: "proposal-1",
        decision: "approve",
        reason: "",
        reviewed_by: "Dana Whitfield",
        reviewed_at: "2026-07-01T00:02:00Z",
      },
    ],
  });
  const newest = round({
    round_id: "round-newest",
    status: "finished",
    stage: "finished",
    verdict: "kept",
    version_id: 2,
    why: "accuracy and grade improved",
    before_scores: {
      evaluation: scores(0.6, 1.2, 1),
      held_out: scores(0.65, 1.4, 2),
    },
    after_scores: {
      evaluation: scores(0.7, 1.6, 1),
      held_out: scores(0.75, 1.8, 2),
    },
    cost: 0.12,
    cost_breakdown: { improver: 0.02, evaluation: 0.08, judge: 0.02 },
    proposals: [reviewed],
  });
  const older = round({
    round_id: "round-older",
    status: "stopped",
    stage: "stopped",
    why: "Stopped by Marcus Oyelaran.",
  });
  mockOverview(overview([newest, older]));
  renderImprovement();
  await screen.findByText("Finished · Kept");
  expect(screen.getByText("Before")).toBeDefined();
  expect(screen.getByText("After")).toBeDefined();
  expect(screen.getAllByText("65.0%").length).toBeGreaterThan(0);
  expect(screen.getAllByText("75.0%").length).toBeGreaterThan(0);
  expect(screen.getAllByText(/Dana Whitfield approved/).length).toBeGreaterThan(
    0,
  );
  expect(screen.getAllByText("$0.1200").length).toBeGreaterThan(0);
  const history = screen.getByLabelText("Round history");
  const items = within(history).getAllByRole("article");
  expect(items[0].textContent).toContain("round-newest");
  expect(items[1].textContent).toContain("round-older");
});
