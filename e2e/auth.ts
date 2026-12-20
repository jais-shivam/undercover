import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const handler = "dana.whitfield@undercover.example";
export const apiKey = "e2e";

export function agentHeaders() {
  return { "X-API-Key": apiKey };
}

export async function handlerHeaders(request: APIRequestContext) {
  const response = await request.post("http://127.0.0.1:8004/auth/v1/token", {
    data: { email: handler, password: "test-password" },
  });
  expect(response.ok()).toBeTruthy();
  const body = (await response.json()) as { access_token: string };
  return { Authorization: `Bearer ${body.access_token}` };
}

export async function signIn(page: Page) {
  await page.goto("/");
  await page.getByLabel("Email address").fill(handler);
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Dana Whitfield")).toBeVisible();
}
