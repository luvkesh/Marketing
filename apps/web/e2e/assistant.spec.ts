import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/**
 * Browser tests run no worker and no live model, so the brand's waiting chat message is
 * answered by the real turn code with a scripted model (apps/api/tests/e2e_assistant_turn.py),
 * as the AssistantTurn workflow would.
 */
function answer(page: Page, mode: "answer" | "held" | "setting" | "fail"): void {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_assistant_turn", match[1]!, match[2]!, mode], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  const last = out.trim().split("\n").at(-1) ?? "";
  expect(last.split(" ")[0]).toBe(mode === "fail" ? "failed" : mode === "held" ? "held" : "answered");
}

async function ask(page: Page, text: string): Promise<void> {
  const panel = page.getByRole("dialog", { name: "Chief MO" });
  await panel.getByPlaceholder("Ask a question, or say what you need…").fill(text);
  await panel.getByRole("button", { name: "Send", exact: true }).click();
  await expect(panel.getByRole("list", { name: "Conversation" }).getByText(text)).toBeVisible();
}

test("ask: the chat answers from checked data, links to pages and runs a request only on Confirm", async ({
  browser,
}) => {
  test.setTimeout(90_000);
  const page = await onboard(browser, `ask-${Date.now()}@example.test`, "Chatty Travel", "Main");

  // The research agent needs a source to read before it can take a question.
  await openPage(page, "Research");
  const reference = page.getByRole("region", { name: "Add a reference" });
  await reference.getByLabel("Title").fill("Monsoon travel outlook");
  await reference.getByLabel("Publisher").fill("Example Research");
  await reference.getByLabel("Link").fill("https://example.test/monsoon");
  await reference.getByRole("button", { name: "Add reference" }).click();
  await expect(reference.getByText('Source "Monsoon travel outlook" added.')).toBeVisible();

  // The panel opens from the floating button on any page, with suggestions while it is empty.
  await page.getByRole("button", { name: "Chief MO, your CMO", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Chief MO" });
  await expect(panel.getByRole("list", { name: "Suggested questions" })).toBeVisible();
  // Replies are also read out by a screen-reader status line, so look inside the list.
  const said = panel.getByRole("list", { name: "Conversation" });

  // An answer with a page to open and a request that waits for the person.
  await ask(page, "How is monsoon travel demand changing?");
  answer(page, "answer");
  await expect(said.getByText("Your content calendar shows what will be posted and when.")).toBeVisible();
  await expect(panel.getByRole("link", { name: "Go to Calendar" })).toBeVisible();
  const request = panel.getByRole("article", {
    name: "Request: Ask the research agent: “How is monsoon travel demand changing?”",
  });
  await expect(request.getByText("For you to confirm")).toBeVisible();
  await expect(request.getByText(/^(30|29) minutes left to confirm$/)).toBeVisible();
  await request.getByRole("button", { name: "Confirm" }).click();
  await expect(request.getByText("Done", { exact: true })).toBeVisible();
  await expect(request.getByText(/The research agent has your question\./)).toBeVisible();
  await expect(request.getByRole("button", { name: "Confirm" })).toHaveCount(0);

  // A number the assistant did not read is held back: the person sees why, not the number.
  await ask(page, "How many visits did we get last week?");
  answer(page, "held");
  await expect(said.getByText(/My answer had a number I could not check against your data/)).toBeVisible();
  await expect(said.getByText("12,450")).toHaveCount(0);

  // A setting behind the second sign-in step becomes a link to its page, never a Confirm.
  await ask(page, "Pause the AI for this brand");
  answer(page, "setting");
  await expect(said.getByText("This change needs a second sign-in step, so you make it on its own page.")).toBeVisible();
  await expect(panel.getByRole("link", { name: "Open Pause" })).toBeVisible();

  // When the AI cannot be reached, the person can try again.
  await ask(page, "What should we post next week?");
  answer(page, "fail");
  await expect(said.getByText("The AI could not be reached just now. Please try again in a few minutes.")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Try again" })).toBeVisible();

  // Following a link closes the panel and opens the page.
  await panel.getByRole("link", { name: "Go to Calendar" }).click();
  await expect(page).toHaveURL(/\/calendar$/);
  await expect(panel).toBeHidden();

  // Every conversation is on Chief Mo's page.
  await openPage(page, "Chief MO");
  await expect(page.getByRole("heading", { name: "Chief MO, your CMO", level: 1 })).toBeVisible();
  await expect(page.getByText("How is monsoon travel demand changing?").first()).toBeVisible();
});
