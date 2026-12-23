import { expect, test, type Page } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

/**
 * Forms never lose what was typed and never mislead (rough-conditions hunt, 2026-12-22).
 * The library side is in test/form-keep.test.ts and test/api-guard.test.ts.
 */

/** Keeps the page's scripts from arriving until the returned function is called. */
async function holdScripts(page: Page): Promise<() => void> {
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(/\/_next\/static\/.*\.js(\?.*)?$/, async (route) => {
    await held;
    await route.continue().catch(() => undefined);
  });
  return release;
}

/** The saves the page sends: by its own script (`script`) or by the browser itself (`native`). */
function countSaves(page: Page, path: RegExp): { script: number; native: number } {
  const saves = { script: 0, native: 0 };
  page.on("request", (r) => {
    if (r.method() !== "POST" || !path.test(new URL(r.url()).pathname)) return;
    if (r.headers()["next-action"]) saves.script++;
    else saves.native++;
  });
  return saves;
}

/** Makes the next save look like it came from an older build of the app (an update went live). */
async function oldPageOnce(page: Page): Promise<void> {
  let once = true;
  await page.route("**/*", async (route) => {
    const request = route.request();
    if (once && request.method() === "POST" && request.headers()["next-action"]) {
      once = false;
      return route.continue({ headers: { ...request.headers(), "next-action": `7f${"0".repeat(40)}` } });
    }
    return route.continue();
  });
}

async function goals(page: Page): Promise<string> {
  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  return page.url();
}

test("a dropped connection during Save keeps the form and says it may not have been saved (t1-1)", async ({ browser }) => {
  const page = await onboard(browser, `keep-drop-${Date.now()}@example.test`, "Keep Drop Co", "Main");
  const url = await goals(page);
  const add = page.getByRole("button", { name: "Add goal" });
  await hydrated(add);
  await page.getByLabel("Name", { exact: true }).fill("Dropped goal");
  await page.context().setOffline(true);
  await add.click();
  await expect(page.getByText(/may not have been saved|may or may not have been saved/)).toBeVisible();
  // The page and what was typed are still there: no error page.
  await expect(page.getByText("Something went wrong")).toBeHidden();
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Dropped goal");
  await page.context().setOffline(false);
  expect(page.url()).toBe(url);
});

test("a gateway page after the API saved says it may have been saved (t1-2)", async ({ browser }) => {
  const page = await onboard(browser, `keep-gw-${Date.now()}@example.test`, "Keep Gateway Co", "Main");
  await goals(page);
  const add = page.getByRole("button", { name: "Add goal" });
  await hydrated(add);
  // The save reaches the server, but its answer is lost on the way back.
  await page.route("**/objectives", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    await route.fetch();
    return route.abort("internetdisconnected");
  });
  await page.getByLabel("Name", { exact: true }).fill("Answer lost goal");
  await add.click();
  await expect(page.getByText(/Check \(open the page again in a new tab\) before you press it again/)).toBeVisible();
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Answer lost goal");
});

test("presses before the page is ready are sent once, and Refresh does not send them again (t2-1, t2-3)", async ({ browser, browserName }) => {
  const page = await onboard(browser, `keep-early-${Date.now()}@example.test`, "Keep Early Co", "Main");
  const url = await goals(page);
  const saves = countSaves(page, /\/objectives$/);
  const release = await holdScripts(page);
  await page.goto(url, { waitUntil: "domcontentloaded" });
  await page.getByLabel("Name", { exact: true }).fill("Pressed three times");
  const add = page.getByRole("button", { name: "Add goal" });
  await add.click({ noWaitAfter: true });
  await add.click({ noWaitAfter: true, timeout: 2000 }).catch(() => undefined);
  await add.click({ noWaitAfter: true, timeout: 2000 }).catch(() => undefined);
  await expect(page.getByText('Goal "Pressed three times" added.')).toBeVisible();
  // WebKit does not report the browser's own form posts as requests. (A second goal of the same
  // name would be refused, so the count of goals at the end cannot tell.)
  const native = browserName === "webkit" ? undefined : 1;
  if (native !== undefined) expect(saves.native).toBe(native);

  // Refresh shows the page again; it does not post the form a second time.
  let dialogs = 0;
  page.on("dialog", (d) => {
    dialogs++;
    void d.accept();
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByText('Goal "Pressed three times" added.')).toBeHidden();
  if (native !== undefined) expect(saves.native).toBe(native);
  expect(dialogs).toBe(0);
  release();
  await page.goto(url);
  await expect(page.getByRole("link", { name: "Pressed three times" })).toHaveCount(1);
});

test("a script clicking Save three times sends it once (t2-7)", async ({ browser }) => {
  const page = await onboard(browser, `keep-triple-${Date.now()}@example.test`, "Keep Triple Co", "Main");
  await goals(page);
  const saves = countSaves(page, /\/objectives$/);
  const add = page.getByRole("button", { name: "Add goal" });
  await hydrated(add);
  await page.getByLabel("Name", { exact: true }).fill("Clicked thrice");
  await add.evaluate((b: HTMLButtonElement) => {
    b.click();
    b.click();
    b.click();
  });
  await expect(page.getByText('Goal "Clicked thrice" added.')).toBeVisible();
  expect(saves.script).toBe(1);
});

test("Save after the sign-in ended signs in again and puts back what was typed (t3-2)", async ({ browser }) => {
  const email = `keep-signin-${Date.now()}@example.test`;
  const page = await onboard(browser, email, "Keep Sign-in Co", "Main");
  await goals(page);
  const add = page.getByRole("button", { name: "Add goal" });
  await hydrated(add);
  await page.getByLabel("Name", { exact: true }).fill("Typed while signed out");
  // Signed out in another tab.
  await page.context().clearCookies();
  await add.click();
  // A working sign-in, at its own address.
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/objectives$/);
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Typed while signed out");
  await expect(page.getByText(/signed in again/)).toBeVisible();
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "Typed while signed out" added.')).toBeVisible();
});

test("after an update, a form in a closed panel opens again with its note (t3-3)", async ({ browser }) => {
  const page = await onboard(browser, `keep-panel-${Date.now()}@example.test`, "Keep Panel Co", "Main");
  await goals(page);
  const add = page.getByRole("button", { name: "Add goal" });
  await hydrated(add);
  await page.getByLabel("Name", { exact: true }).fill("First goal");
  await add.click();
  await page.getByRole("link", { name: "First goal" }).click();
  await page.waitForURL(/\/objectives\/[0-9a-f-]+$/);
  const change = page.getByRole("button", { name: "Change the goal" });
  await hydrated(change);
  await change.click();
  await page.getByLabel("Description (optional)").fill("Typed just before the update");
  await oldPageOnce(page);
  page.on("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Save goal" }).click();
  // The page reloaded into the new build; the panel is open again and the note is seen.
  await expect(page.getByText(/The app was just updated, so the page reloaded/)).toBeVisible();
  await expect(page.getByLabel("Description (optional)")).toBeVisible();
  await expect(page.getByLabel("Description (optional)")).toHaveValue("Typed just before the update");
});

test("after an update, a long text comes back, in its closed section (t3-3, t3-8)", async ({ browser }) => {
  const page = await onboard(browser, `keep-long-${Date.now()}@example.test`, "Keep Long Co", "Main");
  await openPage(page, "Brand guidelines");
  const section = page.locator("details").first();
  await section.locator("summary").click();
  const text = section.getByRole("textbox");
  const confirm = section.getByRole("button", { name: "Confirm section" });
  await hydrated(confirm);
  // About 10,000 characters of words that do not repeat in a pattern.
  const words = ["warm", "plain", "travel", "families", "fares", "honest", "beaches", "visa", "weekend", "monsoon", "trains", "hotels"];
  let seed = 7;
  const long = Array.from({ length: 1700 }, (_, i) => {
    seed = (seed * 48271) % 2147483647;
    return `${words[seed % words.length]}${i % 13 === 0 ? "." : ""}`;
  })
    .join(" ")
    .slice(0, 10_000);
  await text.fill(long);
  await oldPageOnce(page);
  page.on("dialog", (d) => void d.accept());
  await confirm.click();
  // The section starts closed after the reload: it opens, with the note in view.
  await expect(page.getByText(/The app was just updated, so the page reloaded/)).toBeVisible();
  await expect(section.getByRole("textbox")).toHaveValue(long);
});

test("after an update, places picked in a picker come back (t3-7)", async ({ browser }) => {
  const page = await onboard(browser, `keep-pick-${Date.now()}@example.test`, "Keep Pick Co", "Main");
  await openPage(page, "Languages and markets");
  const region = page.getByRole("region", { name: "Where you sell" });
  const add = region.getByRole("button", { name: "Add market" });
  await hydrated(add);
  await region.getByLabel("Name (optional)").fill("North India push");
  await region.getByLabel("State", { exact: true }).selectOption({ index: 2 });
  await region.getByRole("button", { name: "Add place" }).click();
  const places = region.locator('input[type="hidden"][name="places"]');
  const picked = await places.inputValue();
  expect(picked).not.toBe("");
  await oldPageOnce(page);
  page.on("dialog", (d) => void d.accept());
  await add.click();
  await expect(page.getByText(/The app was just updated/)).toBeVisible();
  await expect(region.getByLabel("Name (optional)")).toHaveValue("North India push");
  await expect(places).toHaveValue(picked);
});

test("leaving a form with typed words not yet saved asks first, and not after saving (t2-5)", async ({ browser }) => {
  const page = await onboard(browser, `keep-leave-${Date.now()}@example.test`, "Keep Leave Co", "Main");
  await goals(page);
  const add = page.getByRole("button", { name: "Add goal" });
  await hydrated(add);
  const asked: string[] = [];
  page.on("dialog", (d) => {
    asked.push(d.type());
    void d.accept();
  });
  await page.getByLabel("Name", { exact: true }).fill("Not saved yet");
  await page.reload().catch(() => undefined);
  await expect.poll(() => asked).toEqual(["beforeunload"]);
  // Saved, then left: nothing to ask about.
  await page.goto(page.url());
  await hydrated(add);
  await page.getByLabel("Name", { exact: true }).fill("Saved first");
  await add.click();
  await expect(page.getByText('Goal "Saved first" added.')).toBeVisible();
  await page.reload();
  expect(asked).toEqual(["beforeunload"]);
});

test("emergency stop pressed before the page is ready keeps the reason and stops everything after the code (t2-2)", async ({ browser }) => {
  const page = await onboard(browser, `keep-stop-${Date.now()}@example.test`, "Keep Stop Co", "Main");
  await openPage(page, "Pause");
  await page.getByRole("link", { name: "emergency stop" }).click();
  await expect(page.getByRole("heading", { name: "Emergency stop" })).toBeVisible();
  const url = page.url();
  const release = await holdScripts(page);
  await page.goto(url, { waitUntil: "domcontentloaded" });
  const stop = page.getByRole("region", { name: "Stop everything" });
  await stop.getByLabel("What is going wrong?").fill("Agent posting the wrong prices");
  await stop.getByRole("button", { name: "Stop everything" }).click();
  // The server's answer asks for the second factor; once the page is ready it goes there.
  await expect(page.getByText(/confirm it's you/i).first()).toBeVisible();
  release();
  await page.getByLabel("Authentication code").fill("135790");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/stop$/);
  await expect(page.getByText("Everything in Keep Stop Co is paused.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Organization paused" })).toContainText("Agent posting the wrong prices");
});
