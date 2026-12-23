import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("emergency stop: one page pauses the whole organization after a second factor", async ({ browser }) => {
  const page = await onboard(browser, `stop-${Date.now()}@example.test`, "Red Button Co", "Main");
  const home = page.url();
  await openPage(page, "Pause");
  await page.getByRole("link", { name: "emergency stop" }).click();
  await expect(page.getByRole("heading", { name: "Emergency stop" })).toBeVisible();

  const stop = page.getByRole("region", { name: "Stop everything" });
  await stop.getByLabel("What is going wrong?").fill("Agent posting the wrong prices");
  // The button goes straight on to the second factor, and stops everything on the way back.
  await stop.getByRole("button", { name: "Stop everything" }).click();
  await page.getByLabel("Authentication code").fill("135790");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/stop$/);
  await expect(page.getByText("Everything in Red Button Co is paused.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Organization paused" })).toContainText("Agent posting the wrong prices");

  await page.goto(home);
  await expect(page.getByRole("link", { name: "Pause status: Paused: whole organization" })).toBeVisible();
});
