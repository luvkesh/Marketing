import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

const CONTACTS = ["email,phone,name,tags", "asha.rao@example.test,+919876543210,Asha Rao,goa"].join("\n");

test("lead hunter: a contact added by hand is checked, staged ready to buy, and the stage tiles count it", async ({ browser }) => {
  test.setTimeout(90_000);
  const owner = await onboard(browser, `hunter-${Date.now()}@example.test`, "Hunter Co", "Main");

  await openPage(owner, "Lead Hunter");
  await expect(owner.getByRole("heading", { name: "Lead Hunter" })).toBeVisible();
  await hydrated(owner.getByRole("button", { name: "Find new leads" }));
  await owner.getByRole("button", { name: "Find new leads" }).click();
  await expect(owner.getByText("Nothing new since the last look.")).toBeVisible();
  await expect(owner.getByText("No leads found yet")).toBeVisible();

  await openPage(owner, "Contacts");
  await hydrated(owner.getByRole("button", { name: "Import a file" }));
  await owner.getByRole("button", { name: "Import a file" }).click();
  const file = owner.getByRole("dialog", { name: "Import a CSV file" });
  await file.getByLabel("CSV file", { exact: true }).setInputFiles({ name: "c.csv", mimeType: "text/csv", buffer: Buffer.from(CONTACTS) });
  await file.getByRole("button", { name: "Import" }).click();
  await expect(file.getByText("Imported 1 row.")).toBeVisible();
  await owner.reload();
  await owner.getByRole("link", { name: "Asha Rao" }).click();
  await hydrated(owner.getByRole("button", { name: "Add to Lead Hunter" }));
  await owner.getByRole("button", { name: "Add to Lead Hunter" }).click();
  await expect(owner.getByText("In Lead Hunter as checking.")).toBeVisible();

  await openPage(owner, "Lead Hunter");
  await expect(owner.getByTestId("stage-checking")).toContainText("1");
  const card = owner.getByTestId("hunted-leads").getByRole("listitem").filter({ hasText: "Asha Rao" });
  await expect(card).toContainText("Checking");
  await expect(card.getByTestId("lead-reason")).toHaveText("Asked about buying; still to find out what they need and when they want it.");
  await card.getByText("Check this lead").click();
  await hydrated(card.getByLabel("What do they need?"));
  await card.getByLabel("What do they need?").fill("Goa trip for two in January");
  await card.getByLabel("When do they want it?").selectOption({ label: "This month" });
  await card.getByLabel("Does the budget fit?").selectOption({ label: "Fits what you sell" });
  await card.getByRole("button", { name: "Save the check" }).click();
  await expect(card.getByText("Saved.")).toBeVisible();
  await owner.reload();
  await expect(owner.getByTestId("stage-ready")).toContainText("1");
  await expect(owner.getByTestId("hunted-leads")).toContainText("Ready to buy");
  await expect(owner.getByTestId("hunted-leads")).toContainText("Added by your team");
  await expect(owner.getByTestId("hunted-leads")).toContainText("Needs: Goa trip for two in January.");
  if (process.env.LEAD_HUNTER_SHOT) {
    await owner.setViewportSize({ width: 1280, height: 900 });
    await owner.getByTestId("hunted-leads").getByText("Check this lead").click();
    await expect(owner.getByLabel("What do they need?")).toBeVisible();
    await owner.waitForTimeout(600);
    await owner.screenshot({ path: process.env.LEAD_HUNTER_SHOT });
  }
});
