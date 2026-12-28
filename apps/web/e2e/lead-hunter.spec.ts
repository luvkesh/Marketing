import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

const CONTACTS = ["email,phone,name,tags", "asha.rao@example.test,+919876543210,Asha Rao,goa"].join("\n");

test("lead hunter: a contact added by hand is checked, staged ready to buy, books a call on their page, and the tiles count it", async ({ browser }) => {
  test.setTimeout(150_000);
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
  await expect(owner.getByRole("list", { name: "Checking" })).toContainText("Asha Rao");
  await expect(card.getByTestId("lead-reason")).toHaveText("Asked about buying; still to find out what they need and when they want it.");
  // Picking a lead opens its check in one panel under the board.
  await card.getByRole("link", { name: "Check this lead ›" }).click();
  const check = owner.getByRole("region", { name: "Check Asha Rao" });
  await hydrated(check.getByLabel("What do they need?"));
  await check.getByLabel("What do they need?").fill("Goa trip for two in January");
  await check.getByLabel("When do they want it?").selectOption({ label: "This month" });
  await check.getByLabel("Does the budget fit?").selectOption({ label: "Fits what you sell" });
  await check.getByRole("button", { name: "Save the check" }).click();
  await expect(check.getByText("Saved.")).toBeVisible();
  await owner.reload();
  await expect(owner.getByTestId("stage-ready")).toContainText("1");
  await expect(owner.getByTestId("hunted-leads")).toContainText("Ready to buy");
  await expect(owner.getByTestId("hunted-leads")).toContainText("Added by your team");
  await expect(owner.getByTestId("hunted-leads")).toContainText("Needs: Goa trip for two in January.");
  // No lead came from a post yet: the panel says so instead of showing zeros.
  await expect(owner.getByTestId("post-leads")).toContainText("No lead came from a post");

  // Call booking: turn it on, send the lead's link, the lead books on their own page.
  await owner.getByText("Set when you take calls").click();
  await hydrated(owner.getByRole("button", { name: "Save call booking" }));
  await owner.getByLabel("Leads can book calls").check();
  for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]) {
    await owner.getByLabel(`${day} from`).fill("00:00");
    await owner.getByLabel(`${day} to`).fill("23:55");
  }
  await owner.getByLabel("Hours' notice").fill("0");
  await owner.getByRole("button", { name: "Save call booking" }).click();
  await expect(owner.getByText("Saved. Leads can book calls now.")).toBeVisible();
  await owner.reload();
  await expect(owner.getByTestId("booking-state")).toHaveText("Taking calls");
  // The picked lead's check panel carries the booking link to send.
  const url = await check.getByTestId("booking-link").getByRole("textbox").inputValue();
  expect(url).toMatch(/\/book\/[A-Za-z0-9_-]{64}$/);

  const visitor = await browser.newPage();
  await visitor.goto(new URL(url).pathname);
  await expect(visitor.getByText("Hello Asha Rao, pick a time that suits you.")).toBeVisible();
  await hydrated(visitor.getByRole("button", { name: "Book my call" }));
  const first = await visitor.getByLabel("Time").locator("option:not([disabled])").first().getAttribute("value");
  await visitor.getByLabel("Time").selectOption(first ?? "");
  await visitor.getByLabel("Phone").fill("+91 98765 43210");
  await visitor.getByRole("button", { name: "Book my call" }).click();
  await expect(visitor.getByText("Your call is booked.")).toBeVisible();
  await visitor.reload();
  await expect(visitor.getByTestId("booked-call")).toBeVisible();
  await visitor.close();

  await owner.reload();
  await expect(owner.getByTestId("stage-booked")).toContainText("1");
  await expect(owner.getByTestId("lead-call")).toBeVisible();
  await expect(owner.getByTestId("call-week")).toContainText("Asha Rao");
  if (process.env.LEAD_HUNTER_SHOT) {
    await owner.setViewportSize({ width: 1280, height: 900 });
    await owner.getByTestId("hunted-leads").getByRole("link", { name: "Check this lead ›" }).click();
    await expect(owner.getByLabel("What do they need?")).toBeVisible();
    await owner.waitForTimeout(600);
    await owner.screenshot({ path: process.env.LEAD_HUNTER_SHOT });
  }
});
