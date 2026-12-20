import { expect, test } from "@playwright/test";
import { agentHeaders, handlerHeaders, signIn } from "./auth";

test.describe.configure({ mode: "serial" });

interface RoundApi {
  rounds: {
    round_id: string;
    status: string;
    stage: string;
    proposals: { status: string }[];
    reviews: { reviewed_by: string; decision: string }[];
  }[];
}

interface SettingsApi {
  values: { round_limit: number };
}

test("starts a dispatch and an evaluation through the dashboard", async ({
  page,
  request,
}) => {
  await signIn(page);
  await page.getByLabel("Claim agents at once").fill("4");
  await page.getByRole("button", { name: "Start dispatch" }).click();
  await expect
    .poll(async () => {
      const starts = (await (
        await request.get("http://127.0.0.1:8003/starts")
      ).json()) as { kind: string }[];
      return starts.find((start) => start.kind === "dispatch");
    })
    .toEqual({ kind: "dispatch", n: 4 });

  await page.getByRole("button", { name: "Scoreboard" }).click();
  await page.getByLabel("Evaluation agents at once").fill("5");
  await page.getByLabel("Evaluation set").selectOption("held_out");
  await page.getByLabel("Evaluation size").selectOption("tiny");
  await page.getByRole("button", { name: "Start evaluation" }).click();
  await expect
    .poll(async () => {
      const starts = (await (
        await request.get("http://127.0.0.1:8003/starts")
      ).json()) as { kind: string }[];
      return starts.find((start) => start.kind === "evaluation");
    })
    .toEqual({
      kind: "evaluation",
      n: 5,
      set_name: "held_out",
      size: "tiny",
    });
});

test("an evaluation played through the API appears on the scoreboard", async ({
  page,
  request,
}) => {
  const handlerAuth = await handlerHeaders(request);
  const before = (await (
    await request.get("http://127.0.0.1:8010/api/claims", {
      headers: handlerAuth,
    })
  ).json()) as unknown[];
  const run = (await (
    await request.post("http://127.0.0.1:8010/api/runs", {
      headers: agentHeaders(),
      data: {
        kind: "evaluation",
        n: 5,
        set_name: "evaluation",
        size: "tiny",
        exclude: [],
        version: 0,
        round_id: "",
      },
    })
  ).json()) as { run_id: string; claim_ids: string[] };
  for (const [index, claimId] of run.claim_ids.entries()) {
    const thread = "e2e-eval-" + String(index);
    await request.post(
      "http://127.0.0.1:8010/api/claims/" + claimId + "/attempt",
      { headers: agentHeaders(), data: { thread_id: thread } },
    );
    await request.post(
      "http://127.0.0.1:8010/api/claims/" + claimId + "/decision",
      {
        headers: agentHeaders(),
        data: {
          thread_id: thread,
          decision: {
            outcome: "refer",
            payout: 0,
            rationale: "The handler needs to review this claim.",
            policy_section: "Section 10",
          },
        },
      },
    );
  }
  await request.post(
    "http://127.0.0.1:8010/api/runs/" + run.run_id + "/finish",
    { headers: agentHeaders() },
  );
  const after = (await (
    await request.get("http://127.0.0.1:8010/api/claims", {
      headers: handlerAuth,
    })
  ).json()) as unknown[];
  expect(after).toHaveLength(before.length);

  await signIn(page);
  await page.getByRole("button", { name: "Scoreboard" }).click();
  const panel = page.getByLabel("Evaluation " + run.run_id);
  await expect(panel).toBeVisible();
  await expect(panel.getByText("Decision accuracy")).toBeVisible();
  await expect(panel.getByText("Accuracy", { exact: true })).toBeVisible();
  await expect(panel.getByText("Cost of mistakes")).toBeVisible();
  await expect(panel.getByText("Straight through")).toBeVisible();
  await expect(panel.getByText("Model cost / claim")).toBeVisible();
  await expect(panel.getByText("Time / claim")).toBeVisible();
  await expect(panel.getByText("Whole run")).toBeVisible();
  await expect(
    panel.getByText("Average grade", { exact: true }).first(),
  ).toBeVisible();
  await expect(panel.getByText("Judge cost")).toBeVisible();
  await expect(panel.getByText("$0.0005")).toBeVisible();
  await expect(panel.getByText("B · 2.00").first()).toBeVisible();
  await expect(panel.getByText("Yes · 80.0%").first()).toBeVisible();
  await expect(panel.getByText("Yes · 70.0%").first()).toBeVisible();
  await expect(panel.getByText("Miss", { exact: true }).first()).toBeVisible();
  await expect(panel.locator("td.numeric").first()).toHaveCSS(
    "text-align",
    "right",
  );
  await panel.getByRole("button", { name: /EVAL-/ }).first().click();
  await expect(
    page.getByRole("heading", { name: "Claims queue" }),
  ).toBeVisible();
  await expect(page.getByText(/This is an evaluation copy/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Sign off payout" }),
  ).toHaveCount(0);
});

test("reviews a round proposal, saves a setting and switches theme", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await signIn(page);
  await page.getByRole("button", { name: "Improvement" }).click();
  await expect(
    page.getByRole("heading", { name: "Improvement" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Improvement" }),
  ).toHaveAttribute("aria-current", "page");

  await page.getByRole("button", { name: "Start improvement round" }).click();
  await page.getByRole("button", { name: "Confirm start" }).click();
  await expect(
    page.getByRole("heading", { name: "Review the configuration change" }),
  ).toBeVisible();

  let roundId = "";
  await expect
    .poll(async () => {
      const data = (await (
        await request.get("http://127.0.0.1:8010/api/rounds", {
          headers: agentHeaders(),
        })
      ).json()) as RoundApi;
      roundId = data.rounds[0]?.round_id ?? "";
      return data.rounds[0]?.proposals[0]?.status;
    })
    .toBe("waiting");

  await page.getByRole("button", { name: "Approve proposal" }).click();
  await page.getByRole("button", { name: "Confirm approval" }).click();
  await expect(
    page
      .getByRole("region", { name: "Current round" })
      .getByText("Candidate evaluations 1 of 3"),
  ).toBeVisible();
  await expect
    .poll(async () => {
      const data = (await (
        await request.get("http://127.0.0.1:8010/api/rounds", {
          headers: agentHeaders(),
        })
      ).json()) as RoundApi;
      const round = data.rounds.find((item) => item.round_id === roundId);
      return {
        proposal: round?.proposals[0]?.status,
        review: round?.reviews[0]?.reviewed_by,
        decision: round?.reviews[0]?.decision,
        stage: round?.stage,
      };
    })
    .toEqual({
      proposal: "approved",
      review: "Dana Whitfield",
      decision: "approve",
      stage: "candidate",
    });

  const controlsBefore = await page.getByLabel("Round controls").boundingBox();
  const roundBefore = await page.getByLabel("Current round").boundingBox();
  expect(controlsBefore).not.toBeNull();
  expect(roundBefore).not.toBeNull();
  expect((roundBefore?.x ?? 0) + (roundBefore?.width ?? 0)).toBeLessThanOrEqual(
    1280,
  );
  const polled = await page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/rounds") &&
      response.request().method() === "GET" &&
      response.ok(),
  );
  await polled.finished();
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() => {
          resolve();
        });
      }),
  );
  const controlsAfter = await page.getByLabel("Round controls").boundingBox();
  const roundAfter = await page.getByLabel("Current round").boundingBox();
  expect(controlsAfter?.y).toBeCloseTo(controlsBefore?.y ?? 0, 0);
  expect(roundAfter?.height).toBeCloseTo(roundBefore?.height ?? 0, 0);

  const overflow = await page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);

  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByLabel("Round spending limit").fill("0.75");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Confirm save" }).click();
  const handlerAuth = await handlerHeaders(request);
  await expect
    .poll(async () => {
      const data = (await (
        await request.get("http://127.0.0.1:8010/api/settings", {
          headers: handlerAuth,
        })
      ).json()) as SettingsApi;
      return data.values.round_limit;
    })
    .toBe(0.75);

  await page.getByLabel("Theme").selectOption("dark");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Improvement" }).click();
  await expect(
    page.getByRole("heading", { name: "Improvement" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    ),
  ).toBeLessThanOrEqual(1);

  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByLabel("Theme").selectOption("light");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Improvement" }).click();
  expect(
    await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    ),
  ).toBeLessThanOrEqual(1);

  const finished = await request.post(
    "http://127.0.0.1:8010/api/rounds/" + roundId + "/finish",
    { headers: agentHeaders(), data: { reason: "E2E complete" } },
  );
  expect(finished.ok()).toBeTruthy();
});
