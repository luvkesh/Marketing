import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

const FOCUS = "the monsoon";

/**
 * The opportunity analyst stays a draft until a live evaluation, so the product cannot
 * suggest opportunities yet: have the test helper ask and do what the opportunity suggestion
 * workflow does. Returns the request's status.
 */
function suggestionsAnswered(page: Page): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_opportunity_suggestion", match[1]!, match[2]!, FOCUS], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  // The test modules it borrows from may log first; the result is the last line.
  return (out.trim().split("\n").at(-1) ?? "").split(" ")[0] ?? "";
}

async function recordFinding(page: Page, topic: string, summary: string) {
  const record = page.getByRole("region", { name: "Record a finding" });
  await record.getByLabel("Topic").fill(topic);
  await record.getByLabel("Finding").fill(summary);
  await record.getByLabel("Evidence grade").selectOption({ value: "C" });
  await record.getByRole("checkbox", { name: /India travel outlook 2026/ }).check();
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText(`Finding recorded under "${topic}".`)).toBeVisible();
}

test("opportunity suggestions: a person accepts or rejects each candidate, and code scores the accepted one", async ({
  browser,
}) => {
  const page = await onboard(browser, `suggestions-${Date.now()}@example.test`, "Suggestion Works", "Main");

  await page.getByRole("link", { name: "Objectives", exact: true }).click();
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Bookings");
  await page.getByRole("button", { name: "Create objective" }).click();
  await expect(page.getByText('Objective "Bookings" created.')).toBeVisible();

  await page.getByRole("link", { name: "Research", exact: true }).click();
  const reference = page.getByRole("region", { name: "Add a reference" });
  await reference.getByLabel("Title").fill("India travel outlook 2026");
  await reference.getByLabel("Publisher").fill("Example Research");
  await reference.getByRole("button", { name: "Add reference" }).click();
  await expect(reference.getByText('Source "India travel outlook 2026" added.')).toBeVisible();
  await recordFinding(page, "Hill stations", "Hill station bookings rose in July.");
  await recordFinding(page, "Weekend trips", "Short weekend trips grew across tier-2 cities.");

  // Until the analyst passes a live evaluation, nobody can ask it.
  await page.getByRole("link", { name: "Opportunities", exact: true }).click();
  await page.getByRole("link", { name: "Ask the opportunity analyst" }).click();
  await expect(page.getByRole("heading", { name: "Suggestions from the opportunity analyst", level: 1 })).toBeVisible();
  await expect(page.getByText("No suggestions yet")).toBeVisible();
  const ask = page.getByRole("region", { name: "Ask for suggestions" });
  await expect(ask).toContainText("The opportunity analyst is not active yet");
  await expect(ask.getByRole("button", { name: "Ask the opportunity analyst" })).toHaveCount(0);

  // It read both findings and proposed a candidate from each; neither is an opportunity yet.
  expect(suggestionsAnswered(page)).toBe("answered");
  await page.reload();
  const title = `Opportunities about ${FOCUS}`;
  const asked = page.getByRole("article", { name: title });
  await expect(asked).toContainText("Answered");
  await expect(asked).toContainText("Medium confidence");
  await expect(asked).toContainText("2 findings · 2 candidates, 2 waiting for a person");
  await asked.getByRole("link", { name: title }).click();
  await expect(page.getByRole("heading", { name: title, level: 1 })).toBeVisible();
  const answer = page.getByRole("region", { name: "The analyst’s answer" });
  await expect(answer).toContainText("Two opportunities from the findings.");
  await expect(answer).toContainText("No competitor content was recorded.");
  const given = page.getByRole("region", { name: "Findings it was given" });
  await expect(given).toContainText("Hill stations: Hill station bookings rose in July.");
  await expect(given).toContainText("Weekend trips: Short weekend trips grew across tier-2 cities.");

  const hills = page.getByRole("article", { name: "Candidate: Guide to Hill stations" });
  await expect(hills).toContainText("Hill station bookings rose in July.");
  await expect(hills).toContainText("Grade C");
  await expect(hills).toContainText("Bookings");
  await expect(hills).toContainText("Check the dates before publishing.");
  await hills.getByRole("button", { name: "Accept as an opportunity" }).click();
  await expect(hills).toContainText(/Accepted by a person on \d{1,2} \w{3} \d{4}\./);
  await expect(hills.getByRole("button", { name: "Accept as an opportunity" })).toHaveCount(0);

  const weekends = page.getByRole("article", { name: "Candidate: Guide to Weekend trips" });
  await weekends.getByText("Reject…").click();
  await weekends.getByLabel("Why (optional)").fill("Not this season");
  await weekends.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(weekends).toContainText(/Rejected by a person on \d{1,2} \w{3} \d{4}: Not this season/);
  await expect(page.getByText("2 candidates, all decided")).toBeVisible();

  // Only the accepted one is an opportunity, in the person's name and scored in code.
  await hills.getByRole("link", { name: "See it in opportunities" }).click();
  await expect(page.getByRole("heading", { name: "Opportunities", level: 1 })).toBeVisible();
  const opportunity = page.getByRole("article", { name: "Guide to Hill stations" });
  await expect(opportunity).toContainText("Proposed by the opportunity analyst, accepted by a person");
  await expect(opportunity).toContainText("Coverage");
  await expect(opportunity.getByRole("table", { name: "Score breakdown" })).toBeVisible();
  await expect(page.getByRole("article", { name: "Guide to Weekend trips" })).toHaveCount(0);
});
