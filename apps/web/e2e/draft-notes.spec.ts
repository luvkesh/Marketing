import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";
import { dayFromNow, marketer, planEntry } from "./studio-helpers";

test("studio: a reviewer suggests changes on a draft, the writer puts them in and answers a comment", async ({ browser }) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `notes-owner-${stamp}@example.test`, "Notes Co", "Main");
  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));
  const writer = await marketer(browser, owner, `notes-writer-${stamp}@example.test`);

  await openPage(writer, "Studio");
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages", { exact: true }).fill("Hill stations are a short flight away");
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  const briefUrl = writer.url();
  await writer.getByRole("button", { name: "Send for review" }).click();
  // In review: the writer may take it back, but only an approver sees Approve.
  await expect(writer.getByRole("button", { name: "Back to draft" })).toBeVisible();
  await owner.goto(briefUrl);
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await expect(owner.getByText("Approved. The main version can be written now.")).toBeVisible();

  await writer.reload();
  await writer.getByRole("link", { name: "Write it yourself" }).click();
  await writer.getByLabel("The idea").fill("Cool hill towns for the monsoon.");
  await writer.getByLabel("Headline").fill("Escape to the hills");
  await writer.getByLabel("Main message").fill("The hills are a short flight away.");
  await writer.getByLabel("Text", { exact: true }).fill("Five hill stations are a short flight away, and cool all monsoon.");
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  const firstUrl = writer.url();
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await expect(writer.getByTestId("qa-check").first()).toBeVisible();

  // The reviewer selects the headline in the draft: the form takes the words.
  await owner.goto(firstUrl);
  const notes = owner.getByTestId("draft-notes");
  await hydrated(notes.getByRole("button", { name: "Add a note" }));
  await owner.evaluate(() => {
    const node = document.querySelector('[data-note-field="headline"]')!;
    const range = document.createRange();
    range.selectNodeContents(node);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    node.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });
  await expect(notes.getByLabel("Which part")).toHaveValue("headline");
  await expect(notes.getByLabel("Words to change")).toHaveValue("Escape to the hills");
  await notes.getByLabel("Change them to").fill("Head for the hills");
  await notes.getByRole("button", { name: "Suggest this change" }).click();
  await expect(notes.getByText("Suggestion added.")).toBeVisible();
  await expect(notes.getByTestId("draft-note")).toHaveCount(1);

  // A second one typed by hand, words that are not there refused in plain words first.
  await notes.getByLabel("Which part").selectOption({ label: "Text" });
  await notes.getByLabel("Words to change").fill("Seven");
  await notes.getByLabel("Change them to").fill("Six");
  await notes.getByRole("button", { name: "Suggest this change" }).click();
  await expect(notes.getByText("Those words are not in this part of the draft.")).toBeVisible();
  await notes.getByLabel("Words to change").fill("Five");
  await notes.getByRole("button", { name: "Suggest this change" }).click();
  await expect(notes.getByTestId("draft-note")).toHaveCount(2);

  await notes.getByRole("radio", { name: "Comment" }).check({ force: true });
  await notes.getByLabel("Which part").selectOption({ label: "Text" });
  await notes.getByLabel("Your comment").fill("Which cities are they near?");
  await notes.getByRole("button", { name: "Add comment" }).click();
  await expect(notes.getByText("3 open")).toBeVisible();

  // Sent back with the notes instead of a rejection.
  await expect(owner.getByLabel("What to change")).toHaveValue("Please look at the notes on this draft.");
  await owner.getByRole("button", { name: "Back to draft" }).click();
  await expect(owner.getByRole("button", { name: "Send for checks" })).toBeVisible();

  // The writer puts both changes in at once: a new version, nothing else changed.
  await writer.reload();
  const mine = writer.getByTestId("draft-notes");
  await expect(mine.getByTestId("draft-note")).toHaveCount(3);
  await mine.getByRole("button", { name: "Make all 2 changes" }).click();
  await writer.waitForURL((url) => /\/studio\/content\//.test(url.pathname) && url.toString() !== firstUrl);
  await expect(writer.getByText("Main version 2")).toBeVisible();
  await expect(writer.getByRole("heading", { name: "Head for the hills" })).toBeVisible();
  const detail = writer.getByTestId("master-detail");
  await expect(detail.getByText("Six hill stations are a short flight away, and cool all monsoon.")).toBeVisible();

  // The comment stays open on the new version; the writer answers it.
  await expect(mine.getByTestId("open-notes").getByTestId("draft-note")).toHaveCount(1);

  // The AI writer can be asked to work through what is open; it says so while it works.
  await mine.getByRole("button", { name: "Let the AI handle these notes" }).click();
  await expect(mine.getByTestId("notes-ai-status")).toBeVisible();
  await mine.getByText("Reply", { exact: true }).click();
  await mine.getByLabel("Your answer").fill("Delhi and Mumbai. I will name them in the LinkedIn version.");
  await mine.getByRole("button", { name: "Send", exact: true }).click();
  await expect(mine.getByTestId("note-reply")).toContainText("Delhi and Mumbai.");
  await expect(mine.getByLabel("The writer answered")).toBeVisible();
  await mine.getByText("Earlier notes (2)").click();
  await expect(mine.getByText("Changed in version 2")).toHaveCount(2);

  // Approving settles what is left.
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await expect(writer.getByTestId("qa-check").first()).toBeVisible();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve content" }).click();
  await expect(owner.getByText("Approved. Channel versions can be made now.")).toBeVisible();
  await expect(owner.getByTestId("draft-notes").getByText("No open notes.")).toBeVisible();
});
