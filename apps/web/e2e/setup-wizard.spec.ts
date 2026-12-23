import { expect, test } from "@playwright/test";

import { freshPage } from "./helpers";

test("a new business is walked through setup and its answers are saved", async ({ browser }) => {
  const run = Date.now();
  const page = await freshPage(browser);
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Continue with email" }).click();
  await page.getByLabel("Email").fill(`owner-setup-${run}@example.test`);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.pathname === "/o");
  await page.getByLabel("Company name").fill(`Setup ${run}`);
  await page.getByLabel("First brand").fill("Setup Travels");
  // Tests expect rupees and India time; the form guesses from the browser otherwise.
  await page.getByLabel("Where is your business?").selectOption("IN");
  await page.getByRole("button", { name: "Create business" }).click();
  await page.waitForURL("**/setup");
  await expect(page.getByRole("heading", { name: "Set up your business" })).toBeVisible();
  // Your ads is optional, so six steps count.
  await expect(page.getByText("6 of 6 short steps left")).toBeVisible();

  // 1. Start here: an Instagram page only (website-scan.spec.ts covers reading a website).
  await page.getByLabel("Your Instagram page").fill("@SetupTravels");
  await page.getByRole("button", { name: "Read and fill in for me" }).click();
  await page.waitForURL("**/setup?step=business");

  // 2. The business: nothing read from a website, so the person answers.
  await expect(page.getByText("Nothing read from a website yet")).toBeVisible();
  await page.getByLabel("What kind of business is it?").fill("Online travel agency");
  await page.getByLabel("Your products and services").fill("Flights, hotels and holiday packages.");
  await page.getByLabel(/People/).check();
  await page.getByLabel("United Arab Emirates").check();
  await page.getByRole("button", { name: "Add a language" }).click();
  await page.getByLabel("Languages you speak to customers in: Add a language").fill("Hindi");
  await page.getByLabel("Languages you speak to customers in: Add a language").press("Enter");
  await page.getByRole("button", { name: "WhatsApp" }).click();
  await page.getByRole("button", { name: "Save and continue" }).click();
  await page.waitForURL("**/setup?step=website");

  // 3. The look: no website given, so it asks for one (tests/e2e_brand_scan covers a scan).
  await expect(page.getByRole("button", { name: "Read my website" })).toBeVisible();
  await page.getByRole("link", { name: "Continue" }).click();
  await page.waitForURL("**/setup?step=goals");

  // 4. Goals.
  await page.getByLabel(/More sales/).check();
  await page.getByLabel("Or write your own (optional)").fill("Fill the Goa tours");
  await page.getByRole("button", { name: "Save and continue" }).click();
  await page.waitForURL("**/setup?step=competitors");

  // 5. Competitors.
  await page.getByLabel("Name", { exact: true }).fill("Rival Trips");
  await page.getByLabel("Website (optional)").fill("https://www.rival-trips.example/deals");
  await page.getByLabel("Instagram (optional)").fill("@RivalTrips");
  await page.getByRole("button", { name: "Add competitor" }).click();
  const list = page.getByRole("list", { name: "Your competitors" });
  await expect(list.getByText("Rival Trips")).toBeVisible();
  await expect(list.getByText("rival-trips.example · Instagram @rivaltrips")).toBeVisible();
  // Continue sends the add form (a competitor typed in but not added is added on the way).
  await page.getByRole("button", { name: "Continue" }).click();
  await page.waitForURL("**/setup?step=ads");

  // 6. Ad accounts: IDs only, never a password.
  await expect(page.getByLabel("Meta ad account ID")).toBeVisible();
  await page.getByRole("group", { name: "Where you advertise" }).getByLabel(/Google/).check();
  // The Google form talks only about Google.
  await expect(page.getByLabel("Meta ad account ID")).toHaveCount(0);
  await expect(page.getByText("Business portfolio ID")).toHaveCount(0);
  await expect(page.getByLabel("Manager account ID (optional)")).toBeVisible();
  await page.getByLabel("Google Ads customer ID").fill("123 456 78");
  await page.getByRole("button", { name: "Add ad account" }).click();
  await expect(page.getByText("That number doesn't look right.")).toBeVisible();
  await page.getByLabel("Google Ads customer ID").fill("123-456-7890");
  await page.getByRole("button", { name: "Add ad account" }).click();
  const ads = page.getByRole("list", { name: "Your ad accounts" });
  await expect(ads.getByText("Google Ads 123-456-7890")).toBeVisible();
  await expect(ads.getByText("INR · waiting to be connected")).toBeVisible();
  await page.getByRole("link", { name: "Continue" }).click();
  await page.waitForURL("**/setup?step=accounts");

  // 7. Accounts: skipped here; signing in happens on each platform's own page.
  await expect(page.getByText("this app never asks for your passwords")).toBeVisible();
  await page.getByRole("link", { name: "Continue" }).click();
  await page.waitForURL("**/setup?step=done");
  const summary = page.getByRole("region", { name: "Setup summary" });
  await expect(summary.getByText("Done")).toHaveCount(5);
  // Only an Instagram page was given, so there is no website to take a look from.
  await expect(summary.getByText("Not needed: no website")).toBeVisible();
  await expect(summary.getByRole("link", { name: "Finish this step" })).toHaveCount(1);

  // The answers are on the full pages too.
  await page.getByRole("link", { name: "Go to Home" }).click();
  await page.waitForURL("**/home");
  // Home counts the guided setup's own steps, as the summary did, and leads back into it.
  const tile = page.getByRole("region", { name: "Setup", exact: true });
  await expect(tile.getByText("5 of 6")).toBeVisible();
  await expect(page.getByText("1 of 6 setup steps left.")).toBeVisible();
  await expect(tile.getByRole("link", { name: "Continue the guided setup" })).toHaveAttribute("href", /\/setup$/);
  await page.goto(page.url().replace(/\/home$/, "/objectives"));
  await expect(page.getByRole("link", { name: "More sales" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Fill the Goa tours" })).toBeVisible();
  await page.goto(page.url().replace(/\/objectives$/, "/company"));
  await expect(page.getByLabel("Kind of business")).toHaveValue("Online travel agency");
  await expect(page.getByText(/^English, Hindi/)).toBeVisible();
});
