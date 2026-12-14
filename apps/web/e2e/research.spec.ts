import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("research: every finding cites dated sources, and its grade is capped by them", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `research-${stamp}@example.test`, "Research Works", "Main");
  await page.getByRole("link", { name: "Research", exact: true }).click();
  await expect(page.getByText("No findings yet")).toBeVisible();
  const record = page.getByRole("region", { name: "Record a finding" });
  await expect(record.getByText("Add a source first")).toBeVisible();
  await expect(page.getByRole("region", { name: "Cite a knowledge document" }).getByText("No verified documents yet.")).toBeVisible();

  const reference = page.getByRole("region", { name: "Add a reference" });
  await reference.getByLabel("Title").fill("India travel outlook 2026");
  await reference.getByLabel("Publisher").fill("Example Research");
  await reference.getByLabel("Link").fill("https://example.test/outlook");
  await reference.getByRole("button", { name: "Add reference" }).click();
  await expect(reference.getByText('Source "India travel outlook 2026" added.')).toBeVisible();
  const sources = page.getByRole("region", { name: "Sources" });
  await expect(sources.getByRole("row", { name: /India travel outlook 2026.*Reference.*up to grade C/ })).toBeVisible();

  // Unsourced cannot be saved.
  await record.getByLabel("Topic").fill("Demand");
  await record.getByLabel("Finding").fill("Domestic leisure trips grow fastest in the first quarter.");
  await record.getByLabel("Evidence grade").selectOption({ value: "A" });
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText("Choose at least one source. A finding cannot be saved without one.")).toBeVisible();

  // A published reference cannot carry grade A.
  await record.getByRole("checkbox", { name: /India travel outlook 2026/ }).check();
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText("The grade is stronger than the chosen sources support.")).toBeVisible();
  await expect(record.getByText("These sources allow grade C at best.")).toBeVisible();

  await record.getByLabel("Evidence grade").selectOption({ value: "C" });
  await record.getByLabel("Relevance (%)").fill("80");
  await record.getByText("Page or quote").first().click();
  await record.getByLabel("Page or section in India travel outlook 2026").fill("p. 4");
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText('Finding recorded under "Demand".')).toBeVisible();

  const demand = page.getByRole("region", { name: "Topic: Demand" });
  const finding = demand.getByRole("article", { name: "Domestic leisure trips grow fastest in the first quarter." });
  await expect(finding.getByText("Grade C")).toBeVisible();
  await expect(finding.getByText("Relevance 80%")).toBeVisible();
  await expect(finding.getByRole("link", { name: "India travel outlook 2026" })).toHaveAttribute("href", "https://example.test/outlook");
  await expect(finding.getByText(/Reference · Example Research · retrieved \d{1,2} \w{3} \d{4} · p\. 4/)).toBeVisible();
  await expect(finding.getByText("Demo data")).toHaveCount(0);

  // Archive with a reason; it leaves the active list and keeps the reason.
  await finding.getByText("Archive", { exact: true }).click();
  await finding.getByLabel("Why it no longer holds").fill("Superseded by the 2027 outlook");
  await finding.getByRole("button", { name: "Archive finding" }).click();
  await expect(page.getByText("No findings yet")).toBeVisible();
  await page.getByRole("link", { name: "Archived" }).click();
  await expect(
    page.getByRole("article", { name: "Domestic leisure trips grow fastest in the first quarter." }).getByText(
      /^Archived \d{1,2} \w{3} \d{4}: Superseded by the 2027 outlook$/,
    ),
  ).toBeVisible();
});

test("research: a demo KPI cited from Analytics supports grade A and stays badged as demo", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `research-kpi-${stamp}@example.test`, "Research Metrics", "Main");
  await page.getByRole("link", { name: "Integrations", exact: true }).click();
  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`research-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Demo page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill("2026-11-01");
  await account.getByLabel("To").fill("2026-11-30");
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced:/)).toBeVisible();

  await page.getByRole("link", { name: "Analytics", exact: true }).click();
  const form = page.getByRole("region", { name: "Calculate a KPI" });
  await form.getByLabel("KPI", { exact: true }).selectOption({ value: "ctr" });
  await form.getByLabel("From").fill("2026-11-01");
  await form.getByLabel("To").fill("2026-11-30");
  await form.getByLabel("Data", { exact: true }).selectOption({ value: "demo" });
  await form.getByRole("button", { name: "Calculate" }).click();
  await page.waitForURL(/calculation=/);
  await page.getByRole("region", { name: "KPI result" }).getByRole("button", { name: "Cite in research" }).click();
  await page.waitForURL(/\/research\?cite=/);

  const record = page.getByRole("region", { name: "Record a finding" });
  const kpi = record.getByRole("checkbox", { name: /Click-through rate, 2026-11-01 to 2026-11-30/ });
  await expect(kpi).toBeChecked();
  await expect(record.getByLabel("Evidence grade")).toHaveValue("A");
  await record.getByLabel("Topic").fill("Engagement");
  await record.getByLabel("Finding").fill("November click-through held steady across the month.");
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText('Finding recorded under "Engagement".')).toBeVisible();

  const finding = page.getByRole("article", { name: "November click-through held steady across the month." });
  await expect(finding.getByText("Grade A")).toBeVisible();
  await expect(finding.getByText("Demo data").first()).toBeVisible();
  await expect(finding.getByText(/KPI calculation · Measurement · retrieved/)).toBeVisible();
  await finding.getByRole("link", { name: /Click-through rate, 2026-11-01 to 2026-11-30/ }).click();
  await page.waitForURL(/\/analytics\?calculation=/);
  await expect(page.getByRole("region", { name: "KPI result" }).getByText(/Calculated · demo realm/)).toBeVisible();
});

test("research: a captured web page is read once, refused where robots.txt says no, and cited", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `research-web-${stamp}@example.test`, "Research Pages", "Main");
  await page.getByRole("link", { name: "Research", exact: true }).click();
  const capture = page.getByRole("region", { name: "Capture a web page" });

  // Only public http(s) pages on the standard ports are taken.
  await capture.getByLabel("Page address").fill("https://news.example:8443/monsoon");
  await capture.getByRole("button", { name: "Capture page" }).click();
  await expect(capture.getByText("That address cannot be captured.")).toBeVisible();
  await expect(capture.getByText("Only the standard web ports (80 and 443) are allowed.")).toBeVisible();

  for (const path of ["monsoon", "members"]) {
    await capture.getByLabel("Page address").fill(`https://news.example/${path}`);
    await capture.getByRole("button", { name: "Capture page" }).click();
    await expect(capture.getByText("Reading the page. It appears below when it is done.")).toBeVisible();
  }
  const recent = capture.getByRole("list", { name: "Recent captures" });
  await expect(recent.getByText("Reading")).toHaveCount(2);

  // No worker runs here: read the waiting pages as the worker would. The page refreshes itself.
  const match = /\/o\/([^/]+)\/b\//.exec(new URL(page.url()).pathname);
  execFileSync("uv", ["run", "python", "-m", "tests.e2e_capture", match![1]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  await expect(recent.getByText('Saved as "Monsoon travel outlook"', { exact: false })).toBeVisible({ timeout: 15_000 });
  await expect(recent.getByText("The site's robots.txt does not allow this page to be read.")).toBeVisible();
  await expect(recent.getByText("Refused")).toBeVisible();

  const sources = page.getByRole("region", { name: "Sources" });
  await expect(sources.getByRole("row", { name: /Monsoon travel outlook.*Web page.*up to grade C/ })).toBeVisible();
  await expect(sources.getByRole("link", { name: "Monsoon travel outlook", exact: true })).toHaveAttribute(
    "href",
    "https://news.example/monsoon",
  );
  await expect(sources.getByRole("link", { name: "Snapshot of Monsoon travel outlook" })).toBeVisible();

  const record = page.getByRole("region", { name: "Record a finding" });
  await record.getByLabel("Topic").fill("Seasonal demand");
  await record.getByLabel("Finding").fill("Hill stations gain in the monsoon.");
  await record.getByRole("checkbox", { name: /Monsoon travel outlook/ }).check();
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText('Finding recorded under "Seasonal demand".')).toBeVisible();
  const finding = page.getByRole("article", { name: "Hill stations gain in the monsoon." });
  await expect(finding.getByText(/Web page · news\.example · retrieved \d{1,2} \w{3} \d{4}/)).toBeVisible();

  // The snapshot is the page as it was read, downloaded as text.
  const download = page.waitForEvent("download");
  await finding.getByRole("link", { name: "Snapshot of Monsoon travel outlook" }).click();
  const file = await download;
  expect(readFileSync((await file.path())!, "utf8")).toContain("Hill station bookings rose 12% in July.");
});
