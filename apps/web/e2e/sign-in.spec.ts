import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("the sign-in pop-up offers email and company sign-in (SSO)", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in" }).click();
  const dialog = page.getByRole("dialog", { name: "Welcome to AutoGrow X" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Continue with email" })).toHaveAttribute(
    "href",
    "/auth/login?returnTo=%2Fo%3Fopen%3D1",
  );
  for (const [name, provider] of [["Google", "google"], ["Apple", "apple"], ["Microsoft", "microsoft"]]) {
    await expect(dialog.getByRole("link", { name: `Continue with ${name}` })).toHaveAttribute(
      "href",
      `/auth/login?provider=${provider}&returnTo=%2Fo%3Fopen%3D1`,
    );
  }

  // A company without single sign-on is told so, and the pop-up stays open.
  const work = dialog.getByLabel("Sign in with your company (SSO)");
  await work.fill("asha@no-sso.example.test");
  await dialog.getByRole("button", { name: "Continue with SSO" }).click();
  await expect(dialog.getByRole("alert")).toContainText("hasn't set up single sign-on");
  await expect(work).toHaveValue("asha@no-sso.example.test");

  // A company with it goes on to sign in (locally the dev sign-in stands in for its provider).
  await work.fill("asha@sso.example.test");
  await dialog.getByRole("button", { name: "Continue with SSO" }).click();
  await page.waitForURL("**/auth/dev?**");
  await expect(page.getByRole("heading", { name: "Developer sign-in" })).toBeVisible();

  // The same panel works as a page, for links and browsers without scripts.
  await page.goto("/sign-in");
  await expect(page.getByRole("heading", { name: "Welcome to AutoGrow X" })).toBeVisible();
});

test("the pop-up closes with Escape", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Get started" }).first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
});

test("an app page opened signed out comes back to that page, query and all, after signing in", async ({ browser }) => {
  const email = `return-${Date.now()}@example.com`;
  const page = await onboard(browser, email, "Return Co", "Return Brand");
  const base = new URL(page.url()).pathname.replace(/\/home$/, "");
  await page.context().clearCookies();
  await page.goto(`${base}/calendar?view=week`);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.pathname === `${base}/calendar` && url.searchParams.get("view") === "week");
});

test("a return address that a browser would turn into another site is refused", async ({ page }) => {
  await page.goto(`/auth/login?returnTo=${encodeURIComponent("/\t/evil.example/x")}`);
  await page.getByLabel("Email").fill(`evil-${Date.now()}@example.com`);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/o");
  expect(new URL(page.url()).host).toBe("localhost:3000");
});
