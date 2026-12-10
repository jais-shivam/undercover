import { expect, test } from "@playwright/test";

test("handler signs a held payout and the agent receives the committed sign-off", async ({
  page,
  request,
}) => {
  const path = "/api/claims/CLM-1003";
  const attempt = await request.post(path + "/attempt", {
    data: { thread_id: "e2e-sign-off" },
  });
  expect(attempt.ok()).toBeTruthy();
  const decision = await request.post(path + "/decision", {
    data: {
      thread_id: "e2e-sign-off",
      decision: {
        outcome: "approve",
        payout: 1500,
        rationale: "The attached records document the covered loss.",
        policy_section: "Section 10",
      },
    },
  });
  expect(decision.ok()).toBeTruthy();
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Claims queue" }),
  ).toBeVisible();
  await page.getByRole("button", { name: /CLM-1003/ }).click();
  await page.getByLabel("Signing handler").selectOption("HND-01");
  await page.getByRole("button", { name: "Sign off payout" }).click();
  await expect(
    page.getByText("Signed off by Dana Whitfield", { exact: true }),
  ).toBeVisible();
  await expect(
    page.locator("article").getByText("In progress", { exact: true }),
  ).toBeVisible();
  await expect
    .poll(
      async () =>
        (
          await request.get("http://127.0.0.1:8003/notifications")
        ).json() as Promise<unknown>,
    )
    .toEqual([
      {
        claim_id: "CLM-1003",
        status: "in_progress",
        sign_off: {
          handler: "Dana Whitfield",
          handler_id: "HND-01",
          signed_at: expect.any(String) as unknown,
        },
        payment: null,
      },
    ]);
  await page.getByRole("button", { name: "Agent instructions" }).click();
  await expect(
    page.getByRole("heading", { name: "Claim handling" }),
  ).toBeVisible();
});
