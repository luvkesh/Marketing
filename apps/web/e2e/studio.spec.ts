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
  await writer.getByLabel("Key messages", { exact: true }).fill("Hill stations are a short flight away\nCool weather all season");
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
  await writer.getByLabel("Your idea").fill("A street food reel");
  await writer.getByRole("button", { name: "Add it" }).click();
  await expect(writer.getByTestId("inspiration").filter({ hasText: "A street food reel" })).toBeVisible();
  // A link on its own is not an idea: it goes in the Link field, with the idea in words.
  await writer.getByLabel("Your idea").fill("https://www.instagram.com/reels/DgNN33vhvXY/");
  await writer.getByRole("button", { name: "Add it" }).click();
  await expect(writer.getByText("Say the idea in a few words, and put the link in the Link field.")).toBeVisible();
  await writer.getByLabel("Your idea").fill("");
  // A picture chosen by mistake can be taken out again before it is added.
  const drop = writer.getByTestId("inspiration-drop");
  await drop.getByLabel("Drop a picture here, or choose one").setInputFiles({
    name: "their-reel.png",
    mimeType: "image/png",
    buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64"),
  });
  await expect(drop.getByText("their-reel.png")).toBeVisible();
  await drop.getByRole("button", { name: "Remove the picture" }).click();
  await expect(drop.getByText("Drop a picture here")).toBeVisible();
  await expect(writer.getByLabel("What it is")).toHaveCount(0);

  // A post already on the calendar is made from under the creation box.
  await writer.getByRole("button", { name: "Or make a post already on your calendar" }).click();
  const fromCalendar = writer.getByTestId("from-calendar");
  await fromCalendar.getByRole("checkbox", { name: /A GTA 6 style meme/ }).first().check();
  await fromCalendar.getByRole("button", { name: "Make it for me" }).click();
  const made = writer.getByTestId("auto-post").filter({ hasText: "Monsoon weekend trips" });
  await expect(made.getByText("Brief to approve")).toBeVisible();
  await expect(made.getByText("A GTA 6 style meme")).toBeVisible();

  // An inspiration a post covers now links to that post's brief instead of making another.
  await expect(
    writer.getByTestId("inspiration").filter({ hasText: "A GTA 6 style meme" }).getByTestId("inspiration-in-post"),
  ).toBeVisible();

  // The calendar has no post left to make, so an inspiration's "Make a post" plans a new one:
  // it starts from the inspiration's words, goes on the calendar and gets its brief.
  await writer.getByRole("link", { name: "Make a post from A street food reel" }).click();
  await writer.waitForURL(/\/studio\?make=/);
  await expect(writer.getByTestId("make-from")).toContainText("A street food reel");
  // The one creation box starts from the inspiration's words and covers it.
  const box = writer.getByTestId("create-box");
  await expect(box.getByLabel("What do you want?")).toHaveValue("A street food reel");
  await box.getByRole("button", { name: "Where and when" }).click();
  await box.getByLabel("Where does it go?").selectOption({ label: "Instagram post" });
  await box.getByRole("button", { name: "Make it for me" }).click();
  await expect(writer.getByText("It is on your calendar, and your AI team drafted the brief")).toBeVisible();
  const fresh = writer.getByTestId("auto-post").filter({ hasText: "A street food reel" }).first();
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

test("studio: one creation box makes a picture with the effort picked, and takes files and links", async ({ browser }) => {
  const stamp = Date.now();
  const owner = await onboard(browser, `box-owner-${stamp}@example.test`, "Box Co", "Main");
  await openPage(owner, "Studio");
  const box = owner.getByTestId("create-box");
  await box.getByText("A picture", { exact: true }).click();
  // Each effort says what it costs in credits and how long it takes; Standard is picked first.
  await expect(box.getByText("10 credits a picture", { exact: false })).toBeVisible();
  await expect(box.getByText("35 credits a picture", { exact: false })).toBeVisible();
  await expect(box.getByRole("radio", { name: /Standard/ })).toBeChecked();
  await expect(box.getByTestId("model-quality")).toContainText("What to expect");
  await box.getByText("Best", { exact: true }).click();
  await expect(box.getByRole("radio", { name: /Best/ })).toBeChecked();
  await expect(box.getByText("Uses 35 credits.")).toBeVisible();

  // Files and links can be added and taken out again.
  await box.getByLabel("Drop pictures and videos here, or choose files").setInputFiles([
    {
      name: "our-bag.png",
      mimeType: "image/png",
      buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64"),
    },
    { name: "shop.mp4", mimeType: "video/mp4", buffer: Buffer.from("not really a video") },
  ]);
  await expect(box.getByText("our-bag.png")).toBeVisible();
  await expect(box.getByText("shop.mp4")).toBeVisible();
  await box.getByRole("button", { name: "Remove our-bag.png" }).click();
  await box.getByRole("button", { name: "Remove shop.mp4" }).click();
  await expect(box.getByText("our-bag.png")).toHaveCount(0);
  await box.getByLabel("Add a link (optional)").fill("https://example.com/bag");
  await box.getByRole("button", { name: "Add link" }).click();
  await expect(box.getByText("https://example.com/bag")).toBeVisible();
  await box.getByRole("button", { name: "Remove https://example.com/bag" }).click();

  await box.getByLabel("What do you want?").fill("A leather bag on a sunny beach at noon");
  await box.getByRole("button", { name: "Make the picture" }).click();
  await expect(box.getByText(/Made "A leather bag on a sunny beach at noon"/)).toBeVisible();
});
