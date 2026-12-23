import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** A day and a half cannot pass in a test: backdate the brand's last syncs instead. */
function ageSources(page: Page, hours: number): void {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  execFileSync("uv", ["run", "python", "-m", "tests.e2e_age_sources", match[1]!, match[2]!, String(hours)], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
}

test("integrations: connect a simulated account, sync demo numbers, handle expiry, disconnect", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `int-${stamp}@example.test`, "Signal Labs", "Main");
  await openPage(page, "Connected accounts");
  await expect(page.getByText("No accounts connected")).toBeVisible();
  // Platforms reached with a sign-in offer one Connect press; the ID form offers only the others.
  const tiles = page.getByRole("list", { name: "Accounts you can connect" });
  const ga4 = tiles.getByRole("listitem").filter({ hasText: "Google Analytics 4" });
  await expect(ga4.getByRole("button", { name: "Connect Google Analytics 4" })).toBeVisible();
  await expect(ga4.getByText("Sign in with Google, then pick your website.")).toBeVisible();
  // No Meta app is configured in this environment: Facebook is not open yet, with no setup talk.
  const facebook = tiles.getByRole("listitem").filter({ hasText: "Facebook Pages" });
  await expect(facebook.getByText("Coming soon")).toBeVisible();
  await expect(facebook.getByRole("button")).toHaveCount(0);
  await expect(page.getByText(/Whoever runs this app/)).toHaveCount(0);
  await expect(page.getByLabel("Platform").locator("option")).toHaveText([
    "Simulated social",
    "Amazon SES",
    "Simulated Instagram",
    "Simulated Facebook",
    "Simulated LinkedIn",
    "Simulated X",
    "Simulated YouTube",
    "Simulated WordPress",
    "Simulated Shopify",
    "Simulated Webflow",
    "Simulated email",
    "Simulated Search Console",
    "Simulated Google Analytics",
    "Simulated WhatsApp",
    "Simulated Meta Ads",
    "Simulated Google Ads",
    "Simulated Google Business reviews",
    "Simulated Google Play reviews",
    "Simulated App Store reviews",
    "Simulated HubSpot",
    "Simulated Zoho CRM",
    "Simulated Reddit",
    "Simulated Discord",
  ]);

  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`demo-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('Simulated social account "Demo page" connected.')).toBeVisible();

  const demo = page.getByRole("region", { name: "Demo page account" });
  await expect(demo.getByText("Connected", { exact: true })).toBeVisible();
  await expect(demo.getByText("Demo data")).toBeVisible();
  await expect(demo.getByText("Never synced", { exact: true })).toBeVisible();
  await expect(demo.getByText("No successful sync yet.")).toBeVisible();
  await demo.getByText("Sync numbers").click();
  await demo.getByLabel("From").fill("2026-11-01");
  await demo.getByLabel("To").fill("2026-11-30");
  await demo.getByRole("button", { name: "Sync now" }).click();
  await expect(demo.getByText("Synced: stored 240 new or changed numbers.")).toBeVisible();
  await expect(demo.getByText("Fresh", { exact: true })).toBeVisible();

  // No sync for 40 hours, past the connector's 36-hour target: the account shows stale.
  ageSources(page, 40);
  await page.reload();
  await expect(demo.getByText("Stale", { exact: true })).toBeVisible();
  await expect(demo.getByText(/should sync at least every 36 hours\. It has been stale since/)).toBeVisible();
  // A sync that finds nothing new still brings the numbers up to date.
  await demo.getByText("Sync numbers").click();
  await demo.getByLabel("From").fill("2026-11-01");
  await demo.getByLabel("To").fill("2026-11-30");
  await demo.getByRole("button", { name: "Sync now" }).click();
  await expect(demo.getByText(/^Already synced/)).toBeVisible();
  await expect(demo.getByText("Fresh", { exact: true })).toBeVisible();

  // The simulated platform reports an expired sign-in for this account reference.
  await page.getByLabel("Display name").fill("Expiring page");
  await page.getByLabel("Account ID").fill(`demo-${stamp}:auth_expired`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const expiring = page.getByRole("region", { name: "Expiring page account" });
  await expiring.getByText("Sync numbers").click();
  await expiring.getByRole("button", { name: "Sync now" }).click();
  await expect(expiring.getByText("Sign-in expired", { exact: true })).toBeVisible();
  await expect(expiring.getByText("The sign-in expired. Reconnect the account.")).toBeVisible();
  await expect(expiring.getByRole("button", { name: "Reconnect" })).toBeVisible();

  // The brand's home says so, with where to act.
  await openPage(page, "Home");
  const attention = page.getByRole("region", { name: "Needs attention" });
  await expect(
    attention.getByText("The Expiring page (Simulated social) sign-in expired: reconnect it, then reschedule what it held."),
  ).toBeVisible();
  await attention.getByRole("link", { name: "Open" }).click();
  await page.waitForURL(/\/integrations$/);

  await demo.getByRole("button", { name: "Disconnect" }).click();
  // It asks first.
  await demo.getByRole("button", { name: "Yes, disconnect" }).click();
  await expect(demo.getByText("Disconnected", { exact: true })).toBeVisible();
  await demo.getByRole("button", { name: "Reconnect" }).click();
  await expect(demo.getByText("Connected", { exact: true })).toBeVisible();
});
