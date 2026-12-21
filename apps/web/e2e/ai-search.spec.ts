import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/**
 * AI search (backlog AS.5) on the test assistants: no key is needed, every answer is made
 * up and badged demo, and every count says it is of sampled answers.
 */
test("AI search: questions, a check with test data, sampled counts, sources and what to fix", async ({ browser }) => {
  const page = await onboard(browser, `aisearch-${Date.now()}@example.test`, "Answer Works", "Main");
  await openPage(page, "AI search");
  await expect(page.getByText("No check yet")).toBeVisible();
  await expect(page.getByTestId("ai-search-not-connected")).toContainText("ChatGPT");

  // A real check needs a connected assistant: it never falls back to made-up answers.
  await page.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByText("Add a question first.")).toBeVisible();

  const views = page.getByRole("navigation", { name: "AI search views" });
  await views.getByRole("link", { name: "Your questions" }).click();
  const questions = page.getByRole("region", { name: "Your questions" });
  for (const text of ["best travel agent for europe trips", "who plans group tours from delhi"]) {
    await questions.getByLabel("A question customers ask").fill(text);
    await questions.getByRole("button", { name: "Add question" }).click();
    await expect(questions.getByTestId("ai-search-question").filter({ hasText: text })).toBeVisible();
  }
  await page.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByText("No AI assistant is connected yet.")).toBeVisible();

  await views.getByRole("link", { name: "Overview" }).click();
  await page.getByRole("button", { name: "Try with test data" }).click();
  const latest = page.getByRole("region", { name: "Latest check" });
  await expect(latest.getByTestId("ai-search-tally")).toHaveCount(6);
  await expect(latest.getByText("Test data", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("region", { name: "At a glance" })).toContainText("Where the answers come from");
  // Counts are of sampled answers: two questions, five assistants.
  await expect(latest.getByTestId("ai-search-tally").first()).toContainText(/Named you in \d of 10 sampled answers/);

  // The summary names the first thing to do; the rest is a tab away.
  await expect(page.getByRole("region", { name: "Do this first" })).toBeVisible();
  await views.getByRole("link", { name: /^Answers/ }).click();
  const answers = page.getByRole("region", { name: "Answers" });
  await expect(answers.getByTestId("ai-search-answer")).toHaveCount(10);
  const first = answers.getByTestId("ai-search-answer").first();
  await first.getByRole("button", { name: "Read the answer" }).click();
  // Sources open as links, as the assistants' terms ask.
  await expect(first.getByRole("list", { name: "Sources" }).getByRole("link").first()).toHaveAttribute("href", /^https:/);

  // One check a day for each kind of data.
  await page.getByRole("button", { name: "Try with test data" }).click();
  await expect(page.getByText("Today's check is done.")).toBeVisible();

  // A paused question stays listed and can be asked again.
  await views.getByRole("link", { name: /^Your questions/ }).click();
  const row = questions.getByTestId("ai-search-question").first();
  await row.getByRole("button", { name: "Pause" }).click();
  await expect(row.getByText("paused", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Check every week" }).click();
  await expect(page.getByTestId("ai-search-weekly")).toBeVisible();
});
