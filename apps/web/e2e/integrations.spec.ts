import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("integrations: connect a simulated account, sync demo numbers, handle expiry, disconnect", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `int-${stamp}@example.test`, "Signal Labs", "Main");
  await page.getByRole("link", { name: "Integrations" }).click();
  await expect(page.getByText("No accounts connected")).toBeVisible();

  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`demo-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('Simulated social account "Demo page" connected.')).toBeVisible();

  const demo = page.getByRole("region", { name: "Demo page account" });
  await expect(demo.getByText("connected", { exact: true })).toBeVisible();
  await expect(demo.getByText("Demo data")).toBeVisible();
  await demo.getByText("Sync numbers").click();
  await demo.getByLabel("From").fill("2026-11-01");
  await demo.getByLabel("To").fill("2026-11-30");
  await demo.getByRole("button", { name: "Sync now" }).click();
  await expect(demo.getByText("Synced: stored 300 new or changed numbers.")).toBeVisible();
  await demo.getByRole("button", { name: "Sync now" }).click();
  await expect(demo.getByText(/^Already synced/)).toBeVisible();

  // The simulated platform reports an expired sign-in for this account reference.
  await page.getByLabel("Display name").fill("Expiring page");
  await page.getByLabel("Account ID").fill(`demo-${stamp}:auth_expired`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const expiring = page.getByRole("region", { name: "Expiring page account" });
  await expiring.getByText("Sync numbers").click();
  await expiring.getByRole("button", { name: "Sync now" }).click();
  await expect(expiring.getByText("expired", { exact: true })).toBeVisible();
  await expect(expiring.getByText("credential expired; reconnect the account")).toBeVisible();
  await expect(expiring.getByRole("button", { name: "Reconnect" })).toBeVisible();

  await demo.getByRole("button", { name: "Disconnect" }).click();
  await expect(demo.getByText("revoked", { exact: true })).toBeVisible();
  await demo.getByRole("button", { name: "Reconnect" }).click();
  await expect(demo.getByText("connected", { exact: true })).toBeVisible();
});
