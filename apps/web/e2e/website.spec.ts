import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

/**
 * The worker's read needs the network and the brand profiler a live model: the test helper
 * reads the waiting read from a stand-in brand.example, and asks
 * the profiler as the brand's owner, doing what the workflow does. Returns the helper's last
 * output line (the modules it borrows from may log first).
 */
function helper(page: Page, command: "read" | "draft"): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_website", command, match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return out.trim().split("\n").at(-1) ?? "";
}

test("our website: an owner has it read, and the profiler's proposals wait for a person", async ({ browser }) => {
  const page = await onboard(browser, `website-${Date.now()}@example.test`, "Site Works", "Main");
  await page.getByRole("link", { name: "Research", exact: true }).click();
  await page.waitForURL(/\/research$/);
  await page.getByRole("link", { name: "Our website", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Our website", level: 1 })).toBeVisible();
  await expect(page.getByText("The website has not been read yet")).toBeVisible();
  const ask = page.getByRole("region", { name: "Ask for guideline proposals" });
  // The profiler is active (live evaluation of 2026-12-15); it needs a read first.
  await expect(ask).toContainText("Read the website first.");

  // The owner confirms the domain; without the tick nothing is read.
  const read = page.getByRole("region", { name: "Read our website" });
  await read.getByLabel("Website", { exact: true }).fill("https://www.Brand.example/");
  await read.getByLabel("Most pages").fill("10");
  await read.getByRole("checkbox", { name: "This is the brand’s own website, and it may be read." }).check();
  await read.getByRole("button", { name: "Read the website" }).click();
  await expect(read.getByText("Reading brand.example.", { exact: false })).toBeVisible();
  const reads = page.getByRole("list", { name: "Reads of the website" });
  await expect(reads).toContainText("brand.example");
  await expect(reads).toContainText("Waiting");

  // The worker reads robots.txt, the sitemap, then the pages robots.txt allows.
  expect(helper(page, "read")).toMatch(/^read /);
  await page.reload();
  await expect(reads).toContainText("Read");
  await expect(reads).toContainText("3 pages read");
  await expect(reads).toContainText("Sitemaps: https://brand.example/sitemap.xml (3 pages listed)");
  const pages = page.getByRole("table", { name: "Pages of the latest read" });
  await expect(pages.getByRole("row", { name: /https:\/\/brand\.example\/about/ })).toContainText("Captured");
  await expect(pages.getByRole("row", { name: /flights\/goa/ })).toContainText("Captured");
  await expect(pages).not.toContainText("members");

  // The profiler proposes; its proposals wait on the Guidelines page.
  expect(helper(page, "draft")).toMatch(/^proposed /);
  await page.reload();
  const proposals = page.getByRole("list", { name: "Proposed sections" });
  await expect(page.getByText("Medium confidence")).toBeVisible();
  await expect(proposals).toContainText("Positioning");
  await expect(proposals).toContainText("Example Travel: flights and holidays across India.");
  await expect(proposals).toContainText("It has a number that its quotes do not contain: 1999.");
  await expect(proposals).toContainText("“About us” (About us)");
  await expect(page.getByText("The site shows no content examples.")).toBeVisible();

  await page.getByRole("link", { name: "Confirm or reject them on the Guidelines page" }).click();
  await expect(page.getByRole("heading", { name: "Brand guidelines", level: 1 })).toBeVisible();
  const positioning = page.locator("details", { hasText: "Positioning" }).first();
  await expect(positioning).toContainText("1 AI proposal(s)");
  await positioning.locator("summary").click();
  await expect(positioning).toContainText("Example Travel: flights and holidays across India.");
  await positioning.getByRole("button", { name: "Accept" }).click();
  await expect(positioning).toContainText("Confirmed v1");
});
