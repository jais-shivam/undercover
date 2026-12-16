import { expect, test } from "@playwright/test";
import { signIn } from "./auth";

test.describe.configure({ mode: "serial" });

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
  const before = (await (
    await request.get("http://127.0.0.1:8010/api/claims")
  ).json()) as unknown[];
  const run = (await (
    await request.post("http://127.0.0.1:8010/api/runs", {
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
      { data: { thread_id: thread } },
    );
    await request.post(
      "http://127.0.0.1:8010/api/claims/" + claimId + "/decision",
      {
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
  );
  const after = (await (
    await request.get("http://127.0.0.1:8010/api/claims")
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
  await expect(panel.getByText("Grade", { exact: true }).first()).toBeVisible();
  await expect(panel.getByText("Judge cost")).toBeVisible();
  await expect(panel.getByText("$0.0005")).toBeVisible();
  await expect(panel.getByText("B · 2.00").first()).toBeVisible();
  await expect(panel.getByText("Yes · 80.0%").first()).toBeVisible();
  await expect(panel.getByText("Yes · 70.0%").first()).toBeVisible();
  await expect(panel.getByText("Miss", { exact: true }).first()).toBeVisible();
  await panel.getByRole("button", { name: /EVAL-/ }).first().click();
  await expect(
    page.getByRole("heading", { name: "Claims queue" }),
  ).toBeVisible();
  await expect(page.getByText(/This is an evaluation copy/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Sign off payout" }),
  ).toHaveCount(0);
});
