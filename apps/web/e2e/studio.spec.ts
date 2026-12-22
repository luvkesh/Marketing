import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { dayFromNow, marketer, planEntry } from "./studio-helpers";

test("studio: a marketer starts and submits a brief, and someone else approves it", async ({ browser }) => {
  const stamp = Date.now();
  const owner = await onboard(browser, `studio-owner-${stamp}@example.test`, "Studio Co", "Main");
  await planEntry(owner, "Monsoon hill stations", "Instagram post", dayFromNow(30));
  const writer = await marketer(browser, owner, `studio-writer-${stamp}@example.test`);

  await openPage(writer, "Studio");
  await expect(writer.getByText("No briefs yet")).toBeVisible();
  // AI first: what the AI team makes, then asking it, inspirations, what it caught, its tools.
  await expect(writer.getByRole("heading", { name: "Made by your AI team" })).toBeVisible();
  await expect(writer.getByRole("button", { name: "Make it for me" })).toBeVisible();
  await expect(writer.getByTestId("ai-tool").filter({ hasText: "Claude Opus 5.5" })).toBeVisible();
  // The trend scout (no source needed) waits for its live eval before it can be asked.
  await expect(writer.getByTestId("trend-scout")).toContainText("What's coming up");
  await writer.getByLabel("Your idea").fill("A GTA 6 style meme");
  await writer.getByRole("button", { name: "Add it" }).click();
  await expect(writer.getByTestId("inspiration").filter({ hasText: "A GTA 6 style meme" })).toBeVisible();
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages (optional)").fill("Hill stations are a short flight away\nCool weather all season");
  await writer.getByLabel("What readers should do (optional)").fill("Plan your trip");
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await expect(writer.getByRole("heading", { name: "Monsoon hill stations" })).toBeVisible();
  const detail = writer.getByTestId("brief-detail");
  await expect(detail.getByText("Cool weather all season")).toBeVisible();
  await expect(detail.getByText("Plan your trip")).toBeVisible();

  await writer.getByRole("button", { name: "Due date and notes" }).click();
  await writer.getByLabel("Notes").fill("Lead with Munnar.");
  await writer.getByRole("button", { name: "Save brief" }).click();
  await expect(writer.getByText("Brief saved.")).toBeVisible();
  await expect(detail.getByText("Lead with Munnar.")).toBeVisible();
  await writer.getByRole("button", { name: "Send for review" }).click();
  // In review: a marketer cannot approve, so the writer is offered only Back to draft.
  await expect(writer.getByRole("button", { name: "Back to draft" })).toBeVisible();
  await expect(writer.getByRole("button", { name: "Approve brief" })).toHaveCount(0);

  await openPage(owner, "Studio");
  const row = owner.getByTestId("brief").filter({ hasText: "Monsoon hill stations" });
  await expect(row.getByText("in review")).toBeVisible();
  await row.getByRole("link", { name: "Monsoon hill stations" }).click();
  await owner.getByLabel("Note (optional)").fill("Good to go.");
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await expect(owner.getByText("Approved. The main version can be written now.")).toBeVisible();
  await expect(owner.getByText("Reviewer's note:")).toBeVisible();
  await expect(owner.getByText("Good to go.")).toBeVisible();
});

test("studio: the AI team makes a post that covers the inspiration ticked, and someone else approves its brief", async ({ browser }) => {
  const stamp = Date.now();
  const owner = await onboard(browser, `auto-owner-${stamp}@example.test`, "Auto Co", "Main");
  await planEntry(owner, "Monsoon weekend trips", "Instagram post", dayFromNow(30));
  const writer = await marketer(browser, owner, `auto-writer-${stamp}@example.test`);

  await openPage(writer, "Studio");
  await writer.getByLabel("Your idea").fill("A GTA 6 style meme");
  await writer.getByLabel("What to take from it (optional)").fill("Bold caption over a game-style scene");
  await writer.getByRole("button", { name: "Add it" }).click();
  await expect(writer.getByTestId("inspiration").filter({ hasText: "A GTA 6 style meme" })).toBeVisible();
  // A link on its own is not an idea: it goes in the Link field, with the idea in words.
  await writer.getByLabel("Your idea").fill("https://www.instagram.com/reels/DgNN33vhvXY/");
  await writer.getByRole("button", { name: "Add it" }).click();
  await expect(writer.getByText("Say the idea in a few words, and put the link in the Link field.")).toBeVisible();
  await writer.getByLabel("Your idea").fill("");
  // A picture chosen by mistake can be taken out again before it is added.
  const drop = writer.getByTestId("inspiration-drop");
  await drop.getByLabel("Choose a picture").setInputFiles({
    name: "their-reel.png",
    mimeType: "image/png",
    buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64"),
  });
  await expect(drop.getByText("their-reel.png")).toBeVisible();
  await drop.getByRole("button", { name: "Remove the picture" }).click();
  await expect(drop.getByText("Drop a picture here")).toBeVisible();
  await expect(writer.getByLabel("What it is")).toHaveCount(0);

  await writer.getByRole("checkbox", { name: /A GTA 6 style meme/ }).first().check();
  await writer.getByRole("button", { name: "Make it for me" }).click();
  const made = writer.getByTestId("auto-post").filter({ hasText: "Monsoon weekend trips" });
  await expect(made.getByText("Brief to approve")).toBeVisible();
  await expect(made.getByText("A GTA 6 style meme")).toBeVisible();

  // The calendar has no post left to make, so an inspiration's "Make a post" plans a new one:
  // it starts from the inspiration's words, goes on the calendar and gets its brief.
  await writer.getByRole("link", { name: "Make a post from A GTA 6 style meme" }).click();
  await writer.waitForURL(/\/studio\?make=/);
  await expect(writer.getByTestId("make-from")).toContainText("A GTA 6 style meme");
  await expect(writer.getByLabel("What is the post about?")).toHaveValue("A GTA 6 style meme");
  await expect(writer.getByRole("checkbox", { name: /A GTA 6 style meme/ })).toBeChecked();
  await writer.getByLabel("Where does it go?").selectOption({ label: "Instagram post" });
  await writer.getByRole("button", { name: "Make it for me" }).click();
  await expect(writer.getByText("It is on your calendar, and your AI team drafted the brief")).toBeVisible();
  const fresh = writer.getByTestId("auto-post").filter({ hasText: "A GTA 6 style meme" }).first();
  await expect(fresh.getByText("Brief to approve")).toBeVisible();

  // The writer asked, so the owner approves the brief; the AI writer then starts by itself.
  await openPage(owner, "Studio");
  await owner.getByTestId("auto-post").filter({ hasText: "Monsoon weekend trips" }).getByRole("link", { name: "Brief", exact: true }).click();
  await expect(owner.getByText("Inspirations it must cover")).toBeVisible();
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await expect(owner.getByText("Approved. The main version can be written now.")).toBeVisible();
  await openPage(owner, "Studio");
  await expect(
    owner.getByTestId("auto-post").filter({ hasText: "Monsoon weekend trips" }).getByText(/AI is writing|Post to approve|Ready to write/),
  ).toBeVisible();
});
