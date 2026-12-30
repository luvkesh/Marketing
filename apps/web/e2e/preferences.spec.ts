import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("preferences: theme, language and the organization's currency", async ({ browser }) => {
  const page = await onboard(browser, `prefs-${Date.now()}@example.test`, "Prism Travel", "Main");
  const html = page.locator("html");
  await openPage(page, "Preferences");
  await expect(page.getByRole("heading", { name: "Preferences", exact: true })).toBeVisible();

  // Theme: applies at once, survives a reload (rendered by the server), and auto follows the device.
  await expect(html).not.toHaveAttribute("data-theme");
  await page.getByRole("radio", { name: "Dark" }).click();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("radio", { name: "Dark" })).toHaveAttribute("aria-checked", "true");
  // The account menu offers the same choice on every page.
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("menuitemradio", { name: "Light" }).click();
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.getByRole("menuitemradio", { name: "System" }).click();
  await expect(html).not.toHaveAttribute("data-theme");
  await page.keyboard.press("Escape");

  // Currency: the organization's default pre-fills new budgets.
  const currency = page.getByRole("region", { name: "Currency" });
  // The picker opens its own panel: type a sign, code or name and pick from the list.
  await expect(currency.getByLabel("Default currency")).toContainText("Indian Rupee");
  await currency.getByLabel("Default currency").click();
  const panel = page.getByRole("dialog", { name: "Default currency" });
  await panel.getByRole("combobox", { name: "Search currencies" }).fill("us dollar");
  await panel.getByRole("option", { name: /USD/ }).click();
  await expect(panel).toBeHidden();
  await expect(currency.getByLabel("Default currency")).toContainText("USD");
  await currency.getByRole("button", { name: "Save" }).click();
  await expect(currency.getByText("The default currency is now USD.")).toBeVisible();
  await openPage(page, "Budgets");
  await expect(page.locator('input[name="currency"]')).toHaveValue("USD");
  await expect(page.getByLabel("Currency", { exact: true })).toContainText("US Dollar");
  await openPage(page, "Preferences");

  // Country: plain numbers are grouped its way, and a bare phone number gets its code.
  const country = page.getByRole("region", { name: "Country" });
  await expect(country.getByTestId("number-example")).toHaveText("One hundred thousand is written 1,00,000.");
  await expect(country.getByText("A phone number without a country code gets +91.")).toBeVisible();
  await country.getByLabel("Country").selectOption({ label: "United States" });
  await country.getByRole("button", { name: "Save" }).click();
  await expect(country.getByText("The country is now United States.")).toBeVisible();
  await expect(country.getByTestId("number-example")).toHaveText("One hundred thousand is written 100,000.");
  await openPage(page, "Contacts");
  await page.getByRole("button", { name: "Add a contact" }).click();
  await expect(page.getByText("No country code means +1, your business's country.")).toBeVisible();
  await page.keyboard.press("Escape");
  await openPage(page, "Preferences");
  await expect(page.getByRole("region", { name: "Country" }).getByTestId("number-example")).toHaveText(
    "One hundred thousand is written 100,000.",
  );

  // Language: Hindi changes the page language, the menu and this page.
  const language = page.getByRole("region", { name: "Language" });
  await language.getByLabel("Language").selectOption("hi-IN");
  await language.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("heading", { name: "प्राथमिकताएँ", exact: true })).toBeVisible();
  await expect(html).toHaveAttribute("lang", "hi-IN");
  const menu = page.getByRole("navigation", { name: "Modules" });
  await expect(menu.getByRole("link", { name: "प्राथमिकताएँ", exact: true })).toBeVisible();
  await expect(menu.getByRole("button", { name: "सेटिंग्स", exact: true })).toBeVisible();
  // The top bar follows too: search, Ask and the pause status.
  await expect(page.getByRole("button", { name: /^खोजें…/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "चीफ़ मो, आपके CMO", exact: true })).toBeVisible();
  await expect(page.getByLabel("रोक की स्थिति: AI चालू है")).toBeVisible();
  await page.getByRole("region", { name: "भाषा" }).getByLabel("भाषा").selectOption("en-IN");
  await page.getByRole("region", { name: "भाषा" }).getByRole("button", { name: "सेव करें" }).click();
  await expect(page.getByRole("heading", { name: "Preferences", exact: true })).toBeVisible();
  await expect(html).toHaveAttribute("lang", "en-IN");
});

test("preferences: a person gives their name and the team sees it instead of only the email", async ({ browser }) => {
  const email = `named-${Date.now()}@example.test`;
  const page = await onboard(browser, email, "Named Co", "Main");
  await openPage(page, "Preferences");
  const card = page.getByRole("region", { name: "Your name" });
  await card.getByLabel("Name").fill("Priya Sharma");
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByText("Saved. Your teammates now see you as Priya Sharma.")).toBeVisible();

  await openPage(page, "Team");
  const members = page.getByRole("region", { name: "Members" });
  await expect(members.getByText("Priya Sharma")).toBeVisible();
  await expect(members.getByText(email)).toBeVisible();
});
