import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

const QUESTION = "How is domestic travel demand changing?";

/**
 * The research agent stays a draft until a live evaluation, so the product cannot research
 * questions yet: have the test helper ask one and do what the research question workflow
 * does. Returns the question's status.
 */
function questionAnswered(page: Page): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_research_question", match[1]!, match[2]!, QUESTION], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  // The test modules it borrows from may log first; the result is the last line.
  return (out.trim().split("\n").at(-1) ?? "").split(" ")[0] ?? "";
}

async function addReference(page: Page, title: string) {
  const reference = page.getByRole("region", { name: "Add a reference" });
  await reference.getByLabel("Title").fill(title);
  await reference.getByLabel("Publisher").fill("Example Research");
  await reference.getByRole("button", { name: "Add reference" }).click();
  await expect(reference.getByText(`Source "${title}" added.`)).toBeVisible();
}

test("research questions: a person accepts or rejects each finding the research agent proposes", async ({ browser }) => {
  const page = await onboard(browser, `questions-${Date.now()}@example.test`, "Question Works", "Main");
  await page.getByRole("link", { name: "Research", exact: true }).click();
  await addReference(page, "India travel outlook 2026");
  await addReference(page, "Airline capacity report");

  // Until the agent passes a live evaluation, nobody can ask it.
  await page.getByRole("link", { name: "Ask the research agent" }).click();
  await expect(page.getByRole("heading", { name: "Questions for the research agent", level: 1 })).toBeVisible();
  await expect(page.getByText("No questions yet")).toBeVisible();
  const ask = page.getByRole("region", { name: "Ask a question" });
  await expect(ask).toContainText("The research agent is not active yet");
  await expect(ask.getByRole("button", { name: "Ask the research agent" })).toHaveCount(0);

  // It read both sources and proposed one finding from each; neither is a finding yet.
  expect(questionAnswered(page)).toBe("answered");
  await page.reload();
  const asked = page.getByRole("article", { name: QUESTION });
  await expect(asked).toContainText("Answered");
  await expect(asked).toContainText("Medium confidence");
  await expect(asked).toContainText("2 sources · 2 findings proposed, 2 waiting for a person");
  await asked.getByRole("link", { name: QUESTION }).click();
  await expect(page.getByRole("heading", { name: QUESTION, level: 1 })).toBeVisible();
  const answer = page.getByRole("region", { name: "The agent’s answer" });
  await expect(answer).toContainText("Demand is growing.");
  await expect(answer).toContainText("No competitor prices in the sources.");
  const given = page.getByRole("region", { name: "Sources it could read" });
  await expect(given).toContainText("India travel outlook 2026");
  await expect(given).toContainText("Airline capacity report");

  // The newest source backs the first proposal, at the grade a reference allows.
  const first = page.getByRole("article", { name: "Proposed: Finding 0" });
  await expect(first).toContainText("Grade C");
  await expect(first).toContainText("Relevance 80%");
  await expect(first).toContainText("Airline capacity report");
  await expect(first).toContainText("grew 11%");
  await first.getByRole("button", { name: "Accept as a finding" }).click();
  await expect(first).toContainText(/Accepted by a person on \d{1,2} \w{3} \d{4}\./);
  await expect(first.getByRole("button", { name: "Accept as a finding" })).toHaveCount(0);

  const second = page.getByRole("article", { name: "Proposed: Finding 1" });
  await expect(second).toContainText("Grade D");
  await second.getByText("Reject…").click();
  await second.getByLabel("Why (optional)").fill("The report predates the new routes");
  await second.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(second).toContainText(/Rejected by a person on \d{1,2} \w{3} \d{4}: The report predates the new routes/);
  await expect(page.getByText("2 findings proposed, all decided")).toBeVisible();

  // Only the accepted one is a finding, in the person's name, naming who proposed it.
  await first.getByRole("link", { name: "See it in research" }).click();
  await expect(page.getByRole("heading", { name: "Research", level: 1 })).toBeVisible();
  const finding = page
    .getByRole("region", { name: "Topic: Finding 0" })
    .getByRole("article", { name: "Domestic air travel grew 11% year on year." });
  await expect(finding).toContainText("by a person, proposed by the research agent");
  await expect(finding).toContainText("Grade C");
  await expect(page.getByRole("region", { name: "Topic: Finding 1" })).toHaveCount(0);
});
