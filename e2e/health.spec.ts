import { expect, test } from "@playwright/test";
import { agentHeaders, signIn } from "./auth";

test("handler signs a held payout and it is paid immediately", async ({
  page,
  request,
}) => {
  const path = "/api/claims/CLM-1003";
  const attempt = await request.post(path + "/attempt", {
    headers: agentHeaders(),
    data: { thread_id: "e2e-sign-off" },
  });
  expect(attempt.ok()).toBeTruthy();
  const decision = await request.post(path + "/decision", {
    headers: agentHeaders(),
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
  await signIn(page);
  await expect(
    page.getByRole("heading", { name: "Claims queue" }),
  ).toBeVisible();
  await page.getByRole("button", { name: /CLM-1003/ }).click();
  await page.getByRole("button", { name: "Sign off payout" }).click();
  await expect(
    page.getByText("Signed off by Dana Whitfield", { exact: true }),
  ).toBeVisible();
  await expect(
    page.locator("article").getByRole("heading", { name: "Paid" }),
  ).toBeVisible();
  await expect(
    page.getByText("Payment recorded", { exact: false }),
  ).toBeVisible();
  await expect
    .poll(async () => {
      const response = await request.get(
        "http://127.0.0.1:8010/api/claims/CLM-1003",
        {
          headers: agentHeaders(),
        },
      );
      const claim = (await response.json()) as {
        status: string;
        payment: { amount: number; sign_off: { handler_id: string } } | null;
      };
      return {
        status: claim.status,
        amount: claim.payment?.amount,
        handler: claim.payment?.sign_off.handler_id,
      };
    })
    .toEqual({ status: "decided", amount: 1500, handler: "HND-01" });
  await expect
    .poll(async () => {
      const notifications = (await (
        await request.get("http://127.0.0.1:8003/notifications")
      ).json()) as unknown[];
      return notifications.length;
    })
    .toBe(0);
  await page.getByRole("button", { name: "Configuration" }).click();
  await expect(
    page.getByRole("heading", { name: "Configuration" }),
  ).toBeVisible();
});

test("navigation marks the current page", async ({ page }) => {
  await signIn(page);
  const pages = [
    ["Claims", "Claims queue"],
    ["Scoreboard", "Scoreboard"],
    ["Improvement", "Improvement"],
    ["Configuration", "Configuration"],
    ["Settings", "Settings"],
  ] as const;
  for (const [button, heading] of pages) {
    await page.getByRole("button", { name: button }).click();
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    await expect(page.getByRole("button", { name: button })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(page.locator('nav [aria-current="page"]')).toHaveCount(1);
  }
});
