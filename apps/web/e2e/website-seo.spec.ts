import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

const DESCRIPTION = "Who we are, where we started and the team that plans your trips.";
const TITLE = "Flights, hotels and holidays across India since 2012";

/** Runs one of the API's browser-test helpers for this page's organization and brand. */
function helper(page: Page, module: string, ...rest: string[]): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", module, match[1]!, match[2]!, ...rest], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  // The test modules it borrows from may log first; the result is the last line.
  return out.trim().split("\n").at(-1)!;
}

/**
 * Browser tests run no worker and no live model: one helper reads and audits the site from a
 * stand-in web, and another asks for SEO proposals in the owner's name and answers them with a
 * scripted strategist, as the SeoSuggestion workflow would.
 */
test("website: the SEO strategist's proposals cite their evidence, and a person drafts or rejects each", async ({
  browser,
}) => {
  test.setTimeout(150_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `seo-${stamp}@example.test`, "Seo Co", "Main");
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
  const siteId = siteUrl.split("/").at(-1)!;

  // The strategist is active (its live evaluation passed), so a writer can ask. Browser
  // tests run no worker, so the helper below asks and records an answer itself.
  const card = owner.getByRole("region", { name: "Search suggestions" });
  await expect(card.getByTestId("seo-latest")).toContainText("The SEO strategist suggests page titles and descriptions");
  await card.getByRole("link", { name: "See search suggestions" }).click();
  await owner.waitForURL(/\/seo$/);
  const ask = owner.getByRole("region", { name: "Ask for suggestions" });
  await expect(ask.getByRole("button", { name: "Ask the SEO strategist" })).toBeVisible();
  await expect(ask.getByText("The SEO strategist is not active yet")).toHaveCount(0);
  await expect(owner.getByText("No suggestions yet")).toBeVisible();

  // The audit finds /about without a description and a broken link on the home page.
  expect(helper(owner, "tests.e2e_site_audit", `wp-${stamp}.wordpress.simulated.invalid`)).toMatch(/found 3 opened 3/);
  expect(helper(owner, "tests.e2e_seo_suggestion", siteId)).toMatch(/^answered /);
  await owner.reload();
  const request = owner.getByTestId("seo-request");
  await expect(request).toHaveCount(1);
  await expect(request.getByText("Answered", { exact: true })).toBeVisible();
  await expect(request).toContainText("2 pages looked at; 2 suggestions, 2 waiting for a person.");
  await request.getByRole("link", { name: /^Asked / }).click();
  await owner.waitForURL(/\/seo\/[0-9a-f-]+$/);
  const requestUrl = owner.url();

  const given = owner.getByTestId("seo-pages");
  await expect(given).toContainText("Health check: Missing description (medium): The page has no meta description.");
  await expect(given).toContainText("Health check: Broken link (high): The page links to");
  const proposals = owner.getByTestId("seo-proposal");
  await expect(proposals).toHaveCount(2);
  const about = owner.getByRole("article", { name: "Suggestion for /about", exact: true });
  await expect(about).toContainText("Search result description");
  await expect(about).toContainText("Now: (empty)");
  await expect(about).toContainText(`Suggested: ${DESCRIPTION}`);
  await expect(about).toContainText("Health check: Missing description (medium)");
  await expect(about.getByText("Waiting for a person")).toBeVisible();
  const home = owner.getByRole("article", { name: "Suggestion for /", exact: true });
  await expect(home).toContainText("Now: Home");
  await expect(home).toContainText(`Suggested: ${TITLE}`);
  // A year that nothing the strategist was given states is shown for the person to check.
  await expect(home.getByText("Check this number: 2012")).toBeVisible();

  // Rejecting keeps the person's note.
  await home.getByText("Reject…").click();
  await home.getByLabel("Why (optional)").fill("We started in 2014.");
  await home.getByRole("button", { name: "Reject" }).click();
  await expect(home.getByText(/^Rejected by a person on .*: We started in 2014\.$/)).toBeVisible();

  // Accepting drafts a site change in the person's name, to review and publish as any other.
  await about.getByRole("button", { name: "Draft this change" }).click();
  await owner.waitForURL(/\/changes\/[0-9a-f-]+$/);
  await expect(owner.getByTestId("change-status").getByText("Draft", { exact: true })).toBeVisible();
  const field = owner.getByTestId("diff-field").filter({ hasText: "Meta description" });
  await expect(field).toContainText(DESCRIPTION);
  await expect(owner.getByRole("button", { name: "Send for review" })).toBeVisible();

  await owner.goto(requestUrl);
  await expect(about.getByText(/^Drafted as a change by a person on /)).toBeVisible();
  await expect(about.getByRole("link", { name: "See the change" })).toHaveAttribute("href", /\/changes\/[0-9a-f-]+$/);
  await owner.goto(siteUrl);
  await expect(card.getByTestId("seo-latest")).toContainText("answered. 2 pages looked at; 2 suggestions, all decided.");
});
