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
  // The decision panel now offers the review choices.
  await expect(writer.getByRole("button", { name: "Approve brief" })).toBeVisible();
  // A marketer cannot approve, and nobody approves their own brief.
  await writer.getByRole("button", { name: "Approve brief" }).click();
  await expect(writer.getByText("Your role does not allow this.")).toBeVisible();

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
