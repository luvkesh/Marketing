import { expect, test, type Page } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

/**
 * A page left open while a new version of the app goes live (t3-4, t3-5, t3-9). Its saves
 * name server actions the new server no longer has ("Failed to find Server Action"), and code
 * files it has not loaded yet are gone. Each case reloads into the new version with a plain
 * message instead of the "Something went wrong" screen.
 */

/** Makes the next server-action POST look like it came from an earlier build. */
async function oldBuildOnce(page: Page): Promise<void> {
  let done = false;
  await page.route("**/*", async (route) => {
    const request = route.request();
    const action = request.headers()["next-action"];
    if (done || request.method() !== "POST" || !action) return route.fallback();
    done = true;
    await route.continue({ headers: { ...request.headers(), "next-action": "7f".padEnd(42, "0") } });
  });
}

test("after an update: a calendar drag reloads instead of crashing", async ({ browser }) => {
  const page = await onboard(browser, `update-cal-${Date.now()}@example.test`, "Update Cal Co", "Main");
  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Revenue growth");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "Revenue growth" added.')).toBeVisible();
  await openPage(page, "Calendar");
  await page.waitForURL(/\/calendar$/);
  await page.goto(`${page.url()}?date=2027-01-01`);
  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill("Drag me");
  await plan.getByLabel("Day").fill("2027-01-05");
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: "Instagram carousel" });
  await plan.getByLabel("Goal it serves").selectOption({ label: "Revenue growth" });
  await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Sales for each unit spent on ads" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await expect(plan.getByText('"Drag me" planned.')).toBeVisible();

  const chip = page.getByRole("link", { name: /Drag me/ });
  await oldBuildOnce(page);
  const reloaded = page.waitForEvent("load");
  await chip.dragTo(page.getByRole("cell", { name: "8 Jan 2027", exact: true }));
  await reloaded;
  await expect(page.getByText("Something went wrong")).toHaveCount(0);
  // Nothing was moved: the entry is still on the 5th, and a new drag works.
  await expect(page.getByRole("cell", { name: "5 Jan 2027, 1 entry" })).toContainText("Drag me");
  await hydrated(page.getByRole("link", { name: /Drag me/ }));
  await page.getByRole("link", { name: /Drag me/ }).dragTo(page.getByRole("cell", { name: "8 Jan 2027", exact: true }));
  await expect(page.getByText('"Drag me" moved to 8 Jan 2027.')).toBeVisible();
});

test("after an update: the sign-in button reloads, keeps the email and then signs in", async ({ page }) => {
  await page.goto("/auth/dev?returnTo=/o");
  const email = page.getByLabel("Email");
  await hydrated(email);
  await email.fill(`update-signin-${Date.now()}@example.test`);
  const typed = await email.inputValue();
  await oldBuildOnce(page);
  const reloaded = page.waitForEvent("load");
  await page.getByRole("button", { name: "Sign in" }).click();
  await reloaded;
  await expect(page.getByText("Something went wrong")).toHaveCount(0);
  await expect(page.getByText("The app was just updated, so the page reloaded.")).toBeVisible();
  await expect(page.getByLabel("Email")).toHaveValue(typed);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/o");
});

test("after an update: a missing code file reloads the page, and the menu stays on errors", async ({ browser }) => {
  const page = await onboard(browser, `update-chunk-${Date.now()}@example.test`, "Update Chunk Co", "Main");
  // Code files of pages not opened yet are gone (an old build's files removed after a deploy).
  let missing = 0;
  await page.route(/\/_next\/static\/chunks\/.*\.js(\?.*)?$/, async (route) => {
    if (missing > 0) return route.fallback();
    missing++;
    await route.fulfill({ status: 404, body: "" });
  });
  await openPage(page, "Approvals").catch(() => undefined);
  // Either the page loaded the file another way, or it reloaded once into the new version.
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Something went wrong")).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "Modules" })).toBeVisible();
});
