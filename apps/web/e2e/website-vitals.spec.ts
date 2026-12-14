import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("website: Core Web Vitals show field numbers and lab runs apart, for the site and its pages", async ({
  browser,
}) => {
  const stamp = Date.now();
  const owner = await onboard(browser, `vitals-${stamp}@example.test`, "Speed Co", "Main");
  await owner.getByRole("link", { name: "Integrations" }).click();
  await owner.getByLabel("Platform").selectOption({ label: "Simulated WordPress" });
  await owner.getByLabel("Display name").fill("Main site");
  await owner.getByLabel("Account ID").fill(`speed-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText('Simulated WordPress account "Main site" connected.')).toBeVisible();
  await owner.getByRole("link", { name: "Website", exact: true }).click();
  await owner.getByLabel("Name", { exact: true }).fill("Main site");
  await owner.getByRole("button", { name: "Add site" }).click();
  await owner.waitForURL(/\/website\/[0-9a-f-]+$/);
  const siteUrl = owner.url();

  // No account reads the site yet; the owner connects one from here.
  const vitals = owner.getByRole("region", { name: "Core Web Vitals" });
  await expect(vitals).toContainText("No Core Web Vitals account reads this site.");
  await vitals.getByLabel("Service").selectOption({ label: "Simulated Core Web Vitals" });
  await vitals.getByRole("button", { name: "Read Core Web Vitals" }).click();
  // The connect form gives way to the account's numbers.
  await expect(vitals.getByText("Simulated Chrome UX Report and PageSpeed Insights")).toBeVisible();
  await expect(vitals.getByText("demo", { exact: true })).toBeVisible();
  const field = vitals.getByRole("table", { name: "Field numbers" });
  const lab = vitals.getByRole("table", { name: "Lab runs" });
  await expect(field.getByRole("row", { name: /Whole site Phones/ })).toContainText("Not read yet");

  // Pages read each day beside the whole site.
  await vitals.getByLabel("Pages read each day").fill("/flights\n/nodata");
  await vitals.getByRole("button", { name: "Save pages" }).click();
  await expect(vitals.getByText("2 pages read each day.")).toBeVisible();
  await expect(field.getByRole("row", { name: /\/flights Desktops/ })).toBeVisible();

  // The daily read, asked for by hand from Integrations (browser tests run no scheduler).
  await vitals.getByRole("link", { name: "Read now from Integrations" }).click();
  const account = owner.getByRole("region", { name: /Core Web Vitals for speed-.* account/ });
  await account.getByText("Sync numbers").click();
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced: stored 18 new or changed numbers/)).toBeVisible();

  await owner.goto(siteUrl);
  const site = field.getByRole("row", { name: /Whole site Phones/ });
  await expect(site.getByTestId("vitals-lcp")).toContainText(" ms");
  await expect(site.getByTestId("vitals-lcp")).toContainText(/Good|Needs improvement|Poor/);
  await expect(site.getByTestId("vitals-cls")).toContainText(/^0\.\d\d/);
  await expect(site).toContainText(" to ");
  await expect(field.getByRole("row", { name: /\/nodata Phones/ })).toContainText("Chrome has too few visits");
  await expect(lab.getByRole("row", { name: /\/flights Phones/ })).toContainText("No lab run yet");

  // A lab run of one page: stored as lab data, and the field numbers do not move.
  const before = await field.getByRole("row", { name: /\/flights Phones/ }).innerText();
  await vitals.getByLabel("Page", { exact: true }).selectOption({ label: "/flights" });
  await vitals.getByLabel("Device").selectOption({ label: "Phone" });
  await vitals.getByRole("button", { name: "Run the lab" }).click();
  await expect(vitals.getByText("Lab run stored (phone).")).toBeVisible();
  const run = lab.getByRole("row", { name: /\/flights Phones/ });
  await expect(run.getByTestId("vitals-tbt")).toContainText(" ms");
  await expect(run).toContainText("Run ");
  await expect(run.getByTestId("vitals-lcp")).not.toContainText(/Good|Needs improvement|Poor/);
  await expect(lab.getByRole("row", { name: /\/flights Desktops/ })).toContainText("No lab run yet");
  expect(await field.getByRole("row", { name: /\/flights Phones/ }).innerText()).toBe(before);
});
