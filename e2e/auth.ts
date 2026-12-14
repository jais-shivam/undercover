import { expect, type Page } from "@playwright/test";

export const handler = "dana.whitfield@undercover.example";

export async function signIn(page: Page) {
  await page.goto("/");
  await page.getByLabel("Email address").fill(handler);
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Dana Whitfield")).toBeVisible();
}
