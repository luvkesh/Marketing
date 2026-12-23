import { readFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";


/**
 * The app's own second step on the own sign-in screens (MOS_SECOND_STEP=own): web on :3002,
 * API on :8001, WorkOS twin on :8021 with two-step sign-in Optional. Text and WhatsApp codes
 * are written to CODE_FILE as "<number> <code>" lines.
 */
const WEB = "http://localhost:3002";
// The same path as in playwright.config.ts (the image build leaves e2e/ out, so no shared file).
const CODE_FILE = "/tmp/mos-e2e-second-step-codes.txt";

function lastCode(number: string): string {
  const lines = readFileSync(CODE_FILE, "utf8").trim().split("\n");
  const line = lines.reverse().find((l) => l.startsWith(`${number} `));
  if (!line) throw new Error(`no code sent to ${number}`);
  return line.split(" ")[1] ?? "";
}

async function emailCodeSignIn(page: Page, email: string) {
  await page.goto(`${WEB}/sign-in`);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Continue with email" }).click();
  await page.getByRole("button", { name: "Email me a code instead" }).click();
  await page.getByLabel("Code from the email").fill("123456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

test("a first mobile number at sign-in, then a text code the next time", async ({ page }) => {
  const email = `meera.${Date.now().toString(36)}@second.example.test`;
  const number = `+9198${String(Date.now()).slice(-8)}`;
  await emailCodeSignIn(page, email);

  // No way to get codes yet: add a mobile number, get a text.
  await page.getByLabel("Mobile number").fill(number);
  await page.screenshot({ path: "test-results/own-second-step-phone.png" });
  await page.getByRole("button", { name: "Text me a code" }).click();
  await expect(page.getByText("We sent a 6-digit code by text")).toBeVisible();
  // Until the code is right the session is no use anywhere else.
  await page.getByLabel("Code we sent you").fill("000000");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("That code isn't right")).toBeVisible();
  await page.getByLabel("Code we sent you").fill(lastCode(number));
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/o");
  await expect(page.getByLabel("Company name")).toBeVisible();

  // Next sign-in: the number is there; pick text again.
  await page.context().clearCookies();
  await emailCodeSignIn(page, email);
  await expect(page.getByRole("button", { name: /Text me a code/ })).toBeVisible();
  await page.screenshot({ path: "test-results/own-second-step-choose.png" });
  const before = lastCode(number);
  await page.getByRole("button", { name: /Text me a code/ }).click();
  await expect(page.getByText("We sent a 6-digit code by text")).toBeVisible();
  // A new code each time: the first one no longer counts.
  await expect.poll(() => lastCode(number)).not.toBe(before);
  await page.getByLabel("Code we sent you").fill(lastCode(number));
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/o");
});
