import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/**
 * Browser tests run no worker and reach no website: the helper reads the site from a
 * stand-in web and audits it, as the SiteRead and SiteAudit workflows would.
 */
function readAndAudit(page: Page, domain: string, ...rest: string[]): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_site_audit", match[1]!, match[2]!, domain, ...rest], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return out.trim().split("\n").at(-1)!;
}

test("website: a read of the site is audited, its issues say how much they matter, and a re-read closes the fixed ones", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `audit-${stamp}@example.test`, "Audit Co", "Main");
  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated WordPress" });
  await owner.getByLabel("Display name").fill("Main site");
  await owner.getByLabel("Account ID").fill(`wp-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText('Simulated WordPress account "Main site" connected.')).toBeVisible();
  await openPage(owner, "Website");
  await owner.getByLabel("Name", { exact: true }).fill("Main site");
  await expect(owner.getByLabel("Website editor account", { exact: true })).toHaveValue(/.+/);
  await owner.getByRole("button", { name: "Add site" }).click();
  await owner.waitForURL(/\/website\/[0-9a-f-]+$/);
  const siteUrl = owner.url();

  const audit = owner.getByRole("region", { name: "Health check" });
  await expect(audit.getByText("No health check yet")).toBeVisible();
  await expect(audit.getByRole("link", { name: "Research" })).toHaveAttribute("href", /\/research\/website$/);

  // The site is read: two pages checked, one answers 404, the about page has no description.
  const domain = `wp-${stamp}.wordpress.simulated.invalid`;
  expect(readAndAudit(owner, domain)).toMatch(/found 3 opened 3 fixed 0$/);
  await owner.reload();
  await expect(audit.getByTestId("audit-summary")).toContainText(
    "2 pages checked, 1 not checked; 3 issues (3 new, 0 fixed since the read before).",
  );
  await expect(audit.getByText("3 open: 2 high, 1 medium, 0 low.")).toBeVisible();
  const rows = audit.getByTestId("audit-issue");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("High");
  await expect(rows.nth(0)).toContainText("Page answers an error");
  await expect(rows.nth(0)).toContainText("/gone");
  await expect(rows.nth(0)).toContainText("The page answered 404.");
  await expect(rows.nth(1)).toContainText("Broken link");
  const about = rows.filter({ hasText: "No search result description (meta description)" });
  await expect(about).toContainText("Medium");
  await expect(about).toContainText("/about");
  // A page issue is fixed as a site change of that page; a missing page is not.
  await expect(rows.nth(0).getByRole("link", { name: "Draft a change" })).toHaveCount(0);
  await about.getByRole("link", { name: "Draft a change" }).click();
  await owner.waitForURL(/\/draft\?ref=/);
  await expect(owner.getByRole("heading", { name: "Change /about" })).toBeVisible();

  // Fixed (as site changes would) and read again: the issues close.
  await owner.goto(siteUrl);
  expect(readAndAudit(owner, domain, "fixed")).toMatch(/found 0 opened 0 fixed 3$/);
  await owner.reload();
  await expect(audit.getByText("No open issues.")).toBeVisible();
  const fixed = audit.getByTestId("audit-fixed");
  await expect(fixed.getByRole("listitem")).toHaveCount(3);
  await expect(fixed).toContainText("No search result description (meta description) on /about");
});
