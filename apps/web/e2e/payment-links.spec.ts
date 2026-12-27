import { createHmac } from "node:crypto";

import { expect, test } from "@playwright/test";

import { freshPage, onboard, openPage } from "./helpers";

test("payment links: an owner names the UPI ID, makes a link, and a recorded payment counts as money", async ({ browser, request }) => {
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
  // Save goes straight on to the second factor, and saves on the way back.
  await payee.getByRole("button", { name: "Save UPI ID" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/payment-links/);
  const again = page.getByRole("region", { name: "Where payments go" });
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
  // The image is fetched after the page shows, so wait for it to finish loading.
  await expect.poll(() => poster.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
  const link = await share.getByLabel("Link to share").inputValue();
  expect(link).toMatch(/\/l\/[A-Z2-9]{8}$/);

  // A customer opens the page: who is paid, how much, and a button for their UPI app.
  const visitor = await freshPage(browser);
  await visitor.goto(new URL(link).pathname);
  await expect(visitor.getByRole("heading", { name: "Pay Fare Finders" })).toBeVisible();
  await expect(visitor.getByTestId("pay-amount")).toHaveText("₹499.00");
  // The link's own name is for the team only, and the page is named for the business (w1-1, w1-3).
  await expect(visitor.getByText("Diwali poster")).toHaveCount(0);
  await expect(visitor).not.toHaveTitle(/AutoGrow/);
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
  await expect(payments.getByText(/Counted. It is in Sales' recent orders now/)).toBeVisible();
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

  // The owner's own Razorpay account reports payments: a secret shown once, then a QR code id on the link.
  const auto = page.getByRole("region", { name: "Count payments by themselves with Razorpay" });
  await expect(auto.getByTestId("razorpay-state")).toHaveText("Not set up yet.");
  const hook = await auto.getByLabel("Webhook address").inputValue();
  expect(hook).toMatch(/\/pay\/hooks\/razorpay\/[A-Za-z0-9_-]{64}$/);
  await auto.getByRole("button", { name: "Make the secret" }).click();
  const secret = await auto.getByLabel("Webhook secret").inputValue();
  expect(secret).toMatch(/^[0-9a-f]{64}$/);
  await page.getByTestId("payment-links").getByRole("link", { name: "Diwali poster" }).click();
  const counted = page.getByRole("region", { name: "Count payments by themselves" });
  await counted.getByLabel("Razorpay QR code id").fill("qr_HO2e0813YlchUn");
  await counted.getByRole("button", { name: "Save" }).click();
  await expect(counted.getByTestId("link-razorpay-state")).toContainText("qr_HO2e0813YlchUn");

  // Razorpay's message, signed over its exact bytes; a wrong signature counts nothing.
  const event = JSON.stringify(
    {
      event: "qr_code.credited",
      payload: {
        payment: {
          entity: {
            id: "pay_HO2fEpc9JeOQU5",
            amount: 25000,
            currency: "INR",
            status: "captured",
            created_at: Math.floor(Date.now() / 1000) - 60,
            acquirer_data: { rrn: "116812981837" },
          },
        },
        qr_code: { entity: { id: "qr_HO2e0813YlchUn" } },
      },
    },
    null,
    2,
  );
  const hookPath = new URL(hook).pathname;
  const sent = (signature: string) =>
    request.post(hookPath, {
      data: Buffer.from(event),
      headers: { "Content-Type": "application/json", "X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": "evt_e2e_1" },
    });
  expect((await sent("0".repeat(64))).status()).toBe(401);
  expect((await sent(createHmac("sha256", secret).update(event).digest("hex"))).status()).toBe(204);
  await page.reload();
  await expect(page.getByTestId("link-received")).toContainText("₹749.00");
  await expect(page.getByTestId("link-payment-rows")).toContainText("reported by Razorpay");
  await expect(page.getByTestId("link-payment-rows")).toContainText("Ref 116812981837");
});

test("payment links: a link that is not ours shows nothing to pay", async ({ page }) => {
  await page.goto(`/pay/${"A".repeat(64)}`);
  // An unknown payment link is a real 404 with the shared "This link does not work" card (t2-10).
  await expect(page.getByRole("heading", { name: "This link does not work" })).toBeVisible();
  await expect(page.getByTestId("pay-button")).toHaveCount(0);
});
