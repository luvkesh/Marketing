import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

/**
 * Browser tests run no worker and reach no website: the helper reads the site from a
 * stand-in web and scans it, as the SiteRead and BrandScan workflows would.
 */
function readAndScan(page: Page, domain: string, ...rest: string[]): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_brand_scan", match[1]!, match[2]!, domain, ...rest], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return out.trim().split("\n").at(-1)!;
}

test("website: setup shows what the scan found, keeps what is ticked, and Home shows what changed after a refresh", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const domain = `scan-${stamp}.example`;
  const owner = await onboard(browser, `scan-${stamp}@example.test`, "Scan Co", "Scan Travels");
  expect(readAndScan(owner, domain)).toMatch(/ scanned changed \[\]$/);

  await owner.goto(owner.url().replace(/\/home$/, "/setup?step=website"));
  const step = owner.getByRole("region", { name: "Your look" });
  await expect(step.getByText("“Fly for less”")).toBeVisible();
  await expect(step.getByText("Scan Travels", { exact: true })).toBeVisible();
  await expect(step.getByLabel(/#e4002b/)).toBeChecked();
  await expect(step.getByLabel(/Poppins/)).toBeChecked();
  await expect(step.getByLabel(/Goa trip/)).toBeChecked();
  await expect(step.getByText("₹24,999.00")).toBeVisible();
  // The logo is shown from our own copy of it, and loads.
  const logo = step.getByRole("img", { name: "Logo 1 from your website" });
  await logo.scrollIntoViewIfNeeded();
  await expect(logo).toHaveAttribute("src", /\/research\/brand-scans\/.+\/pictures\//);
  await expect.poll(() => logo.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  // A wide photo is shown whole: cut to the tile's square, its subject at one side is lost.
  const photo = step.getByRole("img", { name: "The beach at Goa" });
  await photo.scrollIntoViewIfNeeded();
  await expect.poll(() => photo.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(640);
  await expect(photo).toHaveCSS("object-fit", "contain");
  await step.getByLabel(/Poppins/).uncheck();
  await step.getByRole("button", { name: "Keep what's ticked" }).click();
  await expect(step.getByText("Saved to your brand guidelines and Products.")).toBeVisible();
  await expect(step.getByText("Kept", { exact: true })).toHaveCount(3);
  await expect(owner.getByRole("navigation", { name: "Setup steps" }).getByText("(done)")).toHaveCount(1);
  // Saved: Continue goes on to the next step without asking to leave unsaved answers.
  await owner.getByRole("link", { name: "Continue", exact: true }).click();
  await owner.waitForURL((url) => url.searchParams.get("step") !== "website");
  await expect(owner.getByRole("dialog", { name: "Leave without saving?" })).toHaveCount(0);

  await owner.goto(owner.url().replace(/\/setup(\?.*)?$/, "/catalog"));
  await expect(owner.getByText("Goa trip", { exact: true })).toBeVisible();
  await owner.goto(owner.url().replace(/\/catalog$/, "/guidelines"));
  await expect(owner.getByLabel("Color palettes guideline")).toHaveValue(/#e4002b \(the site's theme colour\)/);
  await expect(owner.getByLabel("Typography guideline")).toHaveValue("");

  // The site changed; it was read again (Refresh starts that read, the helper finishes it).
  expect(readAndScan(owner, domain, "changed")).toMatch(/changed \['colors', 'products', 'tagline'\]$/);
  await owner.goto(owner.url().replace(/\/guidelines$/, "/home"));
  const card = owner.getByRole("region", { name: "Your website" });
  await expect(card.getByText("4 changes since the read before.")).toBeVisible();
  await expect(card.getByRole("button", { name: "Refresh" })).toBeVisible();
  await card.getByRole("link", { name: "See what we found" }).click();
  await owner.waitForURL("**/setup?step=website");
  const changes = owner.getByRole("region", { name: "What changed since last time" });
  await expect(changes.getByText("Your tagline changed from “Fly for less” to “Fly smarter”.")).toBeVisible();
  await expect(changes.getByText("1 product has a new price.")).toBeVisible();
});
