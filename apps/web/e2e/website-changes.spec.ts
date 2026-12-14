import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";
import { marketer } from "./studio-helpers";

const META = "Meet the people who plan your trips, and how we help families travel across India.";

/**
 * Browser tests run no worker, so nothing reaches the CMS twin from here: the helper sends
 * the queued changes as the SiteChange workflow would (and, for `rollback`, asks for and
 * sends a change's rollback). Returns the helper's last output line.
 */
function siteChanges(page: Page, command: "publish" | "rollback", ...rest: string[]): Record<string, string> {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync(
    "uv",
    ["run", "python", "-m", "tests.e2e_site_changes", command, match[1]!, match[2]!, ...rest],
    { cwd: path.join(__dirname, "..", "..", "api"), encoding: "utf8" },
  );
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, string>;
}

test("website: protected pages say why; a page change is drafted, checked, approved, published and rolled back", async ({
  browser,
}) => {
  const stamp = Date.now();
  const owner = await onboard(browser, `site-${stamp}@example.test`, "Sites Co", "Main");
  await owner.getByRole("link", { name: "Website", exact: true }).click();
  await expect(owner.getByRole("heading", { name: "Website", exact: true })).toBeVisible();
  await expect(owner.getByText("No sites yet")).toBeVisible();

  await owner.getByRole("link", { name: "Integrations" }).click();
  await owner.getByLabel("Platform").selectOption({ label: "Simulated WordPress" });
  await owner.getByLabel("Display name").fill("Main site");
  await owner.getByLabel("Account ID").fill(`wp-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText('Simulated WordPress account "Main site" connected.')).toBeVisible();

  await owner.getByRole("link", { name: "Website", exact: true }).click();
  await owner.getByLabel("Name", { exact: true }).fill("Main site");
  await expect(owner.getByLabel("CMS account", { exact: true })).toHaveValue(/.+/);
  await owner.getByRole("button", { name: "Add site" }).click();
  await owner.waitForURL(/\/website\/[0-9a-f-]+$/);
  await expect(owner.getByRole("heading", { name: "Main site", exact: true })).toBeVisible();
  const siteUrl = owner.url();

  // A protected page says why, and offers no change.
  const pages = owner.getByTestId("site-page");
  const cart = pages.filter({ has: owner.getByText("/cart", { exact: true }) });
  await expect(cart.getByTestId("protected-why")).toContainText("Protected, never changed here:");
  await expect(cart.getByTestId("protected-why")).toContainText("**/cart/** (always protected)");
  await expect(cart.getByRole("link", { name: "Change this page" })).toHaveCount(0);

  // A zone the brand adds needs a second factor; then the page it covers is protected too.
  const zones = owner.getByTestId("zones");
  await zones.getByLabel("Path").fill("/flights-*");
  await zones.getByLabel("Why").fill("Fares come from the booking engine.");
  await zones.getByRole("button", { name: "Add zone" }).click();
  await expect(zones.getByText("Confirm it's you with your second factor, then save again. Nothing was changed.")).toBeVisible();
  await zones.getByRole("link", { name: "Confirm it's you" }).click();
  await owner.getByLabel("Authentication code").fill("123456");
  await owner.getByRole("button", { name: "Confirm" }).click();
  await owner.waitForURL(siteUrl);
  await zones.getByLabel("Path").fill("/flights-*");
  await zones.getByLabel("Why").fill("Fares come from the booking engine.");
  await zones.getByRole("button", { name: "Add zone" }).click();
  await expect(zones.getByText("Protected: /flights-*.")).toBeVisible();
  const goa = pages.filter({ has: owner.getByText("/flights-to-goa", { exact: true }) });
  await expect(goa.getByTestId("protected-why")).toContainText("Fares come from the booking engine.");
  await expect(goa.getByTestId("protected-why")).toContainText("(added by the brand)");

  // A marketer drafts a change from the page as the CMS returns it.
  const writer = await marketer(browser, owner, `site-writer-${stamp}@example.test`);
  await writer.goto(siteUrl);
  const about = writer.getByTestId("site-page").filter({ has: writer.getByText("/about", { exact: true }) });
  await about.getByRole("link", { name: "Change this page" }).click();
  await expect(writer.getByRole("heading", { name: "Change /about" })).toBeVisible();
  await expect(writer.getByLabel("Title", { exact: true })).toHaveValue("About us");
  await expect(writer.getByLabel("Canonical address")).toHaveCount(0);
  await writer.getByLabel("Title", { exact: true }).fill("About our team");
  await writer.getByLabel("Meta description").fill(META);
  await writer.getByRole("button", { name: "Save draft" }).click();
  await writer.waitForURL(/\/changes\/[0-9a-f-]+$/);
  const changeUrl = writer.url();
  const changeId = changeUrl.split("/").at(-1)!;
  const status = writer.getByTestId("change-status");
  await expect(status.getByText("Draft", { exact: true })).toBeVisible();
  const title = writer.getByTestId("diff-field").filter({ hasText: "Title" });
  await expect(title).toContainText("About us");
  await expect(title).toContainText("About our team");
  const preview = writer.frameLocator('iframe[title="Preview of the page"]');
  await expect(preview.getByRole("heading", { name: "About our team" })).toBeVisible();

  await writer.getByRole("button", { name: "Send for review" }).click();
  await expect(status.getByText("In review", { exact: true })).toBeVisible();
  await expect(writer.getByTestId("checks").getByText("passed", { exact: true }).first()).toBeVisible();
  await expect(writer.getByText("You wrote it, so someone else approves or rejects it.")).toBeVisible();
  await expect(writer.getByRole("button", { name: "Approve" })).toHaveCount(0);

  // The owner, who did not write it, approves; the marketer publishes it.
  await owner.goto(changeUrl);
  await owner.getByRole("button", { name: "Approve" }).click();
  await expect(owner.getByTestId("change-status").getByText("Approved", { exact: true })).toBeVisible();
  await writer.reload();
  await writer.getByRole("button", { name: "Publish" }).click();
  await expect(status.getByText("Queued", { exact: true })).toBeVisible();
  await expect(status.getByText("On its way: the change workflow sends it through the Action Gateway.")).toBeVisible();

  expect(siteChanges(writer, "publish")).toEqual({ [changeId]: "published" });
  await writer.reload();
  await expect(status.getByText("Published", { exact: true })).toBeVisible();
  await expect(status.getByRole("link", { name: "Open the published page" })).toHaveAttribute(
    "href",
    `https://wp-${stamp}.wordpress.simulated.invalid/about`,
  );
  await expect(status.getByText(/^Verified /)).toBeVisible();
  await expect(writer.getByRole("button", { name: "Roll back" })).toBeVisible();

  // Rolled back: a change of its own writes back the page as it was.
  const done = siteChanges(writer, "rollback", changeId);
  expect(Object.values(done)).toEqual(["published"]);
  await writer.reload();
  await expect(status.getByText("Rolled back", { exact: true })).toBeVisible();
  await status.getByRole("link", { name: "Its rollback: Published" }).click();
  await expect(writer.getByRole("heading", { name: "Rollback of /about" })).toBeVisible();
  const back = writer.getByTestId("diff-field").filter({ hasText: "Title" });
  await expect(back).toContainText("About our team");
  await expect(back).toContainText("About us");
  await expect(writer.getByRole("link", { name: "The change it rolls back" })).toBeVisible();

  // The site lists both.
  await writer.goto(siteUrl);
  const changes = writer.getByTestId("site-change");
  await expect(changes).toHaveCount(2);
  await expect(changes.filter({ hasText: "Rollback of /about" }).getByText("Published", { exact: true })).toBeVisible();
  await expect(changes.filter({ hasText: "Update of /about" }).getByText("Rolled back", { exact: true })).toBeVisible();
});
