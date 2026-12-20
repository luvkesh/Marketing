import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("payment links: an owner names the UPI ID, makes a link, and a recorded payment counts as money", async ({ browser }) => {
  const page = await onboard(browser, `paylinks-${Date.now()}@example.test`, "Fare Finders", "Main");
  await openPage(page, "Payment links");
  await expect(page.getByRole("heading", { name: "Payment links", exact: true })).toBeVisible();
  const payee = page.getByRole("region", { name: "Where payments go" });
  await expect(payee.getByTestId("payee")).toContainText("No UPI ID yet");
  // No link can be made before money has somewhere to go.
  await expect(page.getByRole("region", { name: "Make a link" })).toHaveCount(0);

  // Naming where money goes asks the owner to confirm it is them.
  await payee.getByLabel("UPI ID", { exact: true }).fill("farefinders@okaxis");
  await payee.getByLabel("Name payers see").fill("Fare Finders");
  await payee.getByRole("button", { name: "Save UPI ID" }).click();
  await payee.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/payment-links/);
  const again = page.getByRole("region", { name: "Where payments go" });
  await again.getByLabel("UPI ID", { exact: true }).fill("farefinders@okaxis");
  await again.getByLabel("Name payers see").fill("Fare Finders");
  await again.getByRole("button", { name: "Save UPI ID" }).click();
  await expect(again.getByTestId("payee")).toContainText("farefinders@okaxis");

  const make = page.getByRole("region", { name: "Make a link" });
  await make.getByLabel("What is it for?").fill("Diwali poster");
  await make.getByLabel("Where will you use it?").selectOption("poster");
  await make.getByLabel("Amount in rupees (optional)").fill("499");
  await make.getByRole("button", { name: "Make link" }).click();
  await page.waitForURL(/\/payment-links\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "Diwali poster" })).toBeVisible();
  // Unknown is not zero: no payment yet.
  await expect(page.getByTestId("link-received")).toContainText("No payment recorded yet.");

  const share = page.getByRole("region", { name: "Share it or print it" });
  const poster = share.getByRole("img", { name: "UPI QR code for Diwali poster" });
  await expect(poster).toBeVisible();
  expect(await poster.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
  const link = await share.getByLabel("Link to share").inputValue();
  expect(link).toMatch(/\/pay\/[A-Za-z0-9_-]{64}$/);

  // A customer opens the page: who is paid, how much, and a button for their UPI app.
  const visitor = await (await browser.newContext()).newPage();
  await visitor.goto(new URL(link).pathname);
  await expect(visitor.getByRole("heading", { name: "Pay Fare Finders" })).toBeVisible();
  await expect(visitor.getByTestId("pay-amount")).toHaveText("₹499.00");
  const href = await visitor.getByTestId("pay-button").getAttribute("href");
  expect(href).toMatch(/^upi:\/\/pay\?pa=farefinders@okaxis&pn=Fare%20Finders&tn=[A-Z2-9]{8}&am=499\.00&cu=INR$/);
  await expect(visitor.getByTestId("pay-qr")).toBeVisible();
  await visitor.close();
  await expect(async () => {
    await page.reload();
    await expect(page.getByTestId("link-opens")).toContainText("1");
  }).toPass({ timeout: 20_000 });

  // The payment reached the bank: recording it makes it count, once.
  const payments = page.getByRole("region", { name: "Payments" });
  await payments.getByLabel("Bank reference number (UTR)").fill("4123 4567 8901");
  await payments.getByRole("button", { name: "Record payment" }).click();
  await expect(payments.getByText("Counted. It now shows in Sales and on the Money page.")).toBeVisible();
  await expect(page.getByTestId("link-received")).toContainText("₹499.00");
  await expect(payments.getByTestId("link-payment-rows")).toContainText("Ref 412345678901");
  await payments.getByLabel("Bank reference number (UTR)").fill("412345678901");
  await payments.getByRole("button", { name: "Record payment" }).click();
  await expect(payments.getByText("A payment with this reference number is already counted.")).toBeVisible();

  await openPage(page, "Sales");
  await expect(page.getByTestId("orders")).toContainText("A payment link");
  await openPage(page, "Payment links");
  await expect(page.getByTestId("payment-links")).toContainText("Diwali poster");
  await expect(page.getByTestId("link-row-received")).toContainText("₹499.00");
});

test("payment links: a link that is not ours shows nothing to pay", async ({ page }) => {
  await page.goto(`/pay/${"A".repeat(64)}`);
  await expect(page.getByText("This payment link does not work")).toBeVisible();
  await expect(page.getByTestId("pay-button")).toHaveCount(0);
});
