import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("emergency stop: one page pauses the whole organization after a second factor", async ({ browser }) => {
  const page = await onboard(browser, `stop-${Date.now()}@example.test`, "Red Button Co", "Main");
  const home = page.url();
  await page.getByRole("link", { name: "Pause switches" }).click();
  await page.getByRole("link", { name: "emergency stop" }).click();
  await expect(page.getByRole("heading", { name: "Emergency stop" })).toBeVisible();

  const stop = page.getByRole("region", { name: "Stop everything" });
  await stop.getByLabel("What is going wrong?").fill("Agent posting the wrong prices");
  await stop.getByRole("button", { name: "Stop everything" }).click();
  await expect(stop.getByText("Confirm it's you with your second factor, then save again. Nothing was changed.")).toBeVisible();
  await stop.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("135790");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/stop$/);

  await stop.getByLabel("What is going wrong?").fill("Agent posting the wrong prices");
  await stop.getByRole("button", { name: "Stop everything" }).click();
  await expect(page.getByText("Everything in Red Button Co is paused.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Organization paused" })).toContainText("Agent posting the wrong prices");

  await page.goto(home);
  await expect(page.getByRole("link", { name: "Pause status: Paused: whole organization" })).toBeVisible();
});
