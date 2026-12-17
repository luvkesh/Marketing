import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";
import { marketer } from "./studio-helpers";

const API = path.join(__dirname, "..", "..", "api");

function brandOf(page: Page): [string, string] {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  return [match[1]!, match[2]!];
}

/** Runs a test-data command of the API for the page's brand and returns its JSON answer. */
function run(page: Page, module: string, command: string): Record<string, unknown> {
  const out = execFileSync("uv", ["run", "python", "-m", module, command, ...brandOf(page)], {
    cwd: API,
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, unknown>;
}

test("trends: a rising search becomes a live, verified page on the WordPress twin", async ({ browser }) => {
  test.setTimeout(180_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `trends-${stamp}@example.test`, "Trends Co", "Main");
  await owner.getByRole("link", { name: "Objectives", exact: true }).click();
  await owner.getByLabel("Name", { exact: true }).fill("More visitors");
  await owner.getByRole("button", { name: "Create objective" }).click();
  await expect(owner.getByText('Objective "More visitors" created.')).toBeVisible();
  await owner.getByRole("link", { name: "Integrations" }).click();
  await owner.getByLabel("Platform").selectOption({ label: "Simulated WordPress" });
  await owner.getByLabel("Display name").fill("Main site");
  await owner.getByLabel("Account ID").fill(`wp-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText('Simulated WordPress account "Main site" connected.')).toBeVisible();
  await owner.getByRole("link", { name: "Website", exact: true }).click();
  await owner.getByLabel("Name", { exact: true }).fill("Main site");
  await owner.getByRole("button", { name: "Add site" }).click();
  await owner.waitForURL(/\/website\/[0-9a-f-]+$/);

  // Two weeks of the site's searches, as a Search Console sync stores them, and a read of
  // the site: the trends are found in code from those numbers.
  expect(run(owner, "tests.e2e_trends", "seed").trends).toContain("kedarnath helicopter booking");
  const writer = await marketer(browser, owner, `trends-writer-${stamp}@example.test`);

  // The trend shows what it rests on; a person rates it and makes it an opportunity.
  await writer.getByRole("link", { name: "Trends", exact: true }).click();
  await writer.waitForURL(/\/trends$/);
  const trend = writer.getByTestId("trend").filter({ hasText: "kedarnath helicopter booking" });
  await expect(trend.getByText("New this week")).toBeVisible();
  await expect(trend.getByText(/Search Console listed “kedarnath helicopter booking” on each day/)).toBeVisible();
  await expect(trend.getByText("not listed", { exact: true })).toBeVisible();
  await trend.getByLabel("How relevant is it to the brand?").selectOption({ label: "Very relevant" });
  await trend.getByRole("button", { name: "Make it an opportunity" }).click();
  await expect(trend.getByRole("button", { name: "Make a page" })).toBeVisible();

  // A page is planned on the site and its brief drafted from the trend.
  await trend.getByLabel("Objective").selectOption({ label: "More visitors" });
  await trend.getByRole("button", { name: "Make a page" }).click();
  const row = writer.getByTestId("trend-page").filter({ hasText: "kedarnath helicopter booking" });
  await expect(row.getByText("Brief drafted")).toBeVisible();
  await row.getByRole("button", { name: "Go on: send the brief for review" }).click();
  await expect(row.getByText("Brief in review")).toBeVisible();
  await expect(row.getByTestId("waiting")).toHaveText(
    "A person other than its writer approves or rejects the brief.",
  );
  const trendsUrl = writer.url();

  // Another person approves the brief; the content is asked for by itself. No writer runs
  // here, so a person writes it.
  await row.getByRole("link", { name: "Brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await expect(owner.getByText("Approved. Master content can be written for it.")).toBeVisible();
  await writer.goto(trendsUrl);
  await expect(row.getByText("Content being written")).toBeVisible();
  expect(run(writer, "tests.e2e_trends", "stop-writers").stopped).toBe(1);
  await row.getByRole("link", { name: "Brief" }).click();
  await writer.getByRole("link", { name: "Write master content" }).click();
  await writer.getByLabel("Concept").fill("Flying to Kedarnath, plainly explained.");
  await writer.getByLabel("Headline").fill("Kedarnath by helicopter");
  await writer.getByLabel("Core message").fill("The flight takes minutes from the valley.");
  await writer.getByLabel("Body").fill("Flying to Kedarnath by helicopter takes minutes from the valley.");
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await writer.getByRole("button", { name: "Send to QA" }).click();
  await expect(writer.getByTestId("qa-panel").getByTestId("qa-check").first()).toBeVisible();
  const contentUrl = writer.url();
  await owner.goto(contentUrl);
  await owner.getByRole("button", { name: "Approve content" }).click();
  await expect(owner.getByText("Approved. It can now be adapted for channels.")).toBeVisible();

  // The blog post is asked for by itself; a person writes it and another approves it.
  await writer.goto(trendsUrl);
  await expect(row.getByText("Blog post being written")).toBeVisible();
  expect(run(writer, "tests.e2e_trends", "stop-writers").stopped).toBe(1);
  await writer.goto(contentUrl);
  await writer.getByRole("link", { name: "Adapt for a channel" }).click();
  await writer.getByRole("button", { name: "Continue" }).click();
  await writer
    .getByLabel("Text", { exact: true })
    .fill(
      "Flying to Kedarnath by helicopter takes eight minutes from the valley.\n\n## Helipads\n\n- Phata\n- Guptkashi",
    );
  await writer.getByRole("button", { name: "Save adaptation" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await writer.getByRole("button", { name: "Send to QA" }).click();
  await expect(writer.getByTestId("qa-panel").getByText("Within the format's limits")).toBeVisible();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve adaptation" }).click();
  await expect(owner.getByText("Approved for this channel.")).toBeVisible();

  // The page is drafted and sent for review by itself; its checks ran. At L1 it waits for a
  // person, who approves it; going on asks for it to be published through the gateway.
  await writer.goto(trendsUrl);
  await expect(row.getByText("Page in review")).toBeVisible();
  await row.getByRole("link", { name: "/blog/kedarnath-by-helicopter" }).click();
  await writer.waitForURL(/\/changes\/[0-9a-f-]+$/);
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve" }).click();
  await expect(owner.getByTestId("change-status").getByText("Approved", { exact: true })).toBeVisible();
  await writer.goto(trendsUrl);
  await row.getByRole("button", { name: "Go on: publish the page" }).click();
  await expect(row.getByText("Going live")).toBeVisible();
  const sent = run(writer, "tests.e2e_site_changes", "publish");
  expect(Object.values(sent)).toEqual(["published"]);

  await writer.reload();
  await expect(row.getByText("Live, verified")).toBeVisible();
  await expect(row.getByRole("link", { name: "Open the live page" })).toHaveAttribute(
    "href",
    `https://wp-${stamp}.wordpress.simulated.invalid/blog/kedarnath-by-helicopter`,
  );
  await expect(trend.getByText("It has a page: see above.")).toBeVisible();
});
