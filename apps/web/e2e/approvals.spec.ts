import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

/**
 * Agents do not submit actions through the product until publishing (P4/P5), so an agent's
 * request is seeded through the real gateway service (apps/api/tests/e2e_seed_approval.py).
 */
function seedApproval(page: Page, text: string): void {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const decision = execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_approval", match[1]!, match[2]!, text], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  expect(decision.trim()).toBe("needs_approval");
}

test("approvals: a person rejects with a reason and approves the exact content", async ({ browser }) => {
  const page = await onboard(browser, `appr-${Date.now()}@example.test`, "Queue Co", "Main");
  seedApproval(page, "Monsoon fares to Goa from ₹3,999");
  await openPage(page, "Approvals");
  const request = page.getByRole("region", { name: "Publish content request" });
  await expect(request.getByText("Monsoon fares to Goa from ₹3,999")).toBeVisible();
  await expect(request.getByText("Channel specialist (AI, version 1)")).toBeVisible();
  await expect(request.getByText("Your autonomy setting asks a person to approve this before it goes ahead.")).toBeVisible();
  await expect(request.getByText(/Expires in (2 days|47 hours)/)).toBeVisible();

  await request.getByLabel("Reason").fill("The fare is not confirmed yet.");
  await request.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByText("Rejected. It will not go ahead.")).toBeVisible();
  await expect(page.getByText("Nothing is waiting for approval")).toBeVisible();
  await page.getByRole("link", { name: "Rejected", exact: true }).click();
  await expect(page.getByText("The fare is not confirmed yet.")).toBeVisible();

  seedApproval(page, "Weekend getaways to Jaipur");
  await page.getByRole("link", { name: "Waiting", exact: true }).click();
  const second = page.getByRole("region", { name: "Publish content request" });
  await expect(second.getByText("Weekend getaways to Jaipur")).toBeVisible();
  await second.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Approved. It can now go ahead exactly as shown.")).toBeVisible();
  await page.getByRole("link", { name: "Approved", exact: true }).click();
  await expect(page.getByText("Weekend getaways to Jaipur")).toBeVisible();
  // An approved request says what became of it, and never claims it went out before it did.
  await expect(page.getByTestId("approval-outcome")).toContainText("Not carried out yet");
});

test("approvals: ticked low-risk requests are approved together", async ({ browser }) => {
  const page = await onboard(browser, `appr-many-${Date.now()}@example.test`, "Batch Co", "Main");
  for (const text of ["Diwali fares to Dubai", "Long weekend in Coorg", "Visa tips for Thailand"]) {
    seedApproval(page, text);
  }
  await openPage(page, "Approvals");
  const together = page.getByRole("region", { name: "Approve several at once" });
  await together.getByRole("button", { name: "Approve the ticked requests" }).click();
  await expect(together.getByText("Tick at least one request first.")).toBeVisible();

  const requests = page.getByRole("region", { name: "Publish content request" });
  await expect(requests).toHaveCount(3);
  for (const text of ["Diwali fares to Dubai", "Visa tips for Thailand"]) {
    await requests.filter({ hasText: text }).getByLabel("Tick to approve with others").check();
  }
  await together.getByRole("button", { name: "Approve the ticked requests" }).click();
  await expect(page.getByText("2 requests approved. Each can now go ahead exactly as shown.")).toBeVisible();
  // One request is left, so there is nothing to tick any more.
  await expect(requests).toHaveCount(1);
  await expect(requests.getByText("Long weekend in Coorg")).toBeVisible();
  await expect(together).toHaveCount(0);
  await page.getByRole("link", { name: "Approved", exact: true }).click();
  await expect(page.getByText("Diwali fares to Dubai")).toBeVisible();
  await expect(page.getByText("Visa tips for Thailand")).toBeVisible();
});

test("approvals: one request opens on its own page on a phone and is approved there", async ({ browser }) => {
  const page = await onboard(browser, `appr-one-${Date.now()}@example.test`, "Pocket Co", "Main");
  seedApproval(page, "New Year fares to Bali");
  await openPage(page, "Approvals");
  const fingerprint = page.getByRole("region", { name: "Publish content request" });
  await expect(fingerprint.getByText("New Year fares to Bali")).toBeVisible();
  // The digest's short link: /a/<org>/<brand>/<request> (the id is read from the request's form).
  const id = (await fingerprint.locator("input[id^='approve-']").getAttribute("id"))!.replace("approve-", "");
  const [, org, brand] = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname)!;
  const link = `/a/${org}/${brand}/${id}`;

  // Without a session the link asks for sign-in, will come back to the request's own page (a
  // page its forms can post to, not the short link), and decides nothing.
  const stranger = await browser.newContext();
  const outside = await stranger.newPage();
  await outside.goto(link);
  const own = `/o/${org}/b/${brand}/approvals/${id}`;
  await expect(outside).toHaveURL(new RegExp(`/auth/.*returnTo=${encodeURIComponent(own)}$`));
  await stranger.close();
  expect((await page.request.get("/a/x/y/z", { maxRedirects: 0 })).status()).toBe(404);
  // A cut-off link shows the app's own "Page not found", not a blank page.
  const cut = await page.context().newPage();
  await cut.goto(`/a/${org}/${brand}/nothex`);
  await expect(cut.getByText("Page not found", { exact: true })).toBeVisible();
  await cut.close();

  const phone = await browser.newContext({
    viewport: { width: 390, height: 844 },
    storageState: await page.context().storageState(),
  });
  const small = await phone.newPage();
  await small.goto(link);
  const request = small.getByRole("region", { name: "Publish content request" });
  await expect(request.getByText("New Year fares to Bali")).toBeVisible();
  await expect(request.getByText("Channel specialist (AI, version 1)")).toBeVisible();
  // The request fits the phone's width (the top bar's own width is another page's concern).
  const box = await request.boundingBox();
  expect(box!.x >= 0 && box!.x + box!.width <= 390).toBe(true);
  await request.getByRole("button", { name: "Approve" }).click();
  await expect(small.getByText("Approved. It can now go ahead exactly as shown.")).toBeVisible();

  // The same link afterwards shows the decision and offers no buttons.
  await small.goto(link);
  await expect(small).toHaveURL(new RegExp(`/approvals/${id}$`));
  await expect(small.getByText("This request is approved. There is nothing left to decide.")).toBeVisible();
  await expect(small.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await phone.close();
});

test("approvals: signing in from a digest link opens the request, and Approve works there", async ({ browser }) => {
  const email = `appr-link-${Date.now()}@example.test`;
  const page = await onboard(browser, email, "Link Co", "Main");
  seedApproval(page, "Spring fares to Kochi");
  await openPage(page, "Approvals");
  const listed = page.getByRole("region", { name: "Publish content request" });
  await expect(listed.getByText("Spring fares to Kochi")).toBeVisible();
  const id = (await listed.locator("input[id^='approve-']").getAttribute("id"))!.replace("approve-", "");
  const [, org, brand] = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname)!;

  // Signed out, as when the link is opened from the email on another device.
  const other = await browser.newContext();
  const fresh = await other.newPage();
  await fresh.goto(`/a/${org}/${brand}/${id}`);
  await expect(fresh).toHaveURL(/\/auth\//);
  await fresh.getByLabel("Email").fill(email);
  await fresh.getByRole("button", { name: "Sign in" }).click();
  // The address is the request's own page, so its buttons post there (not to the short link).
  await expect(fresh).toHaveURL(new RegExp(`/o/${org}/b/${brand}/approvals/${id}$`));
  const request = fresh.getByRole("region", { name: "Publish content request" });
  await expect(request.getByText("Spring fares to Kochi")).toBeVisible();
  await hydrated(request.getByRole("button", { name: "Approve" }));
  await request.getByRole("button", { name: "Approve" }).click();
  await expect(fresh.getByText("Approved. It can now go ahead exactly as shown.")).toBeVisible();
  await other.close();
});

test("approvals: a person turns on the daily email of what waits for them", async ({ browser }) => {
  const email = `appr-mail-${Date.now()}@example.test`;
  const page = await onboard(browser, email, "Digest Co", "Main");
  await openPage(page, "Approvals");
  const card = page.getByRole("region", { name: "This list by email" });
  await expect(card.getByText(`sent to ${email}`)).toBeVisible();
  await hydrated(card.getByLabel("At what time"));
  await card.getByLabel("At what time").fill("08:30");
  await card.getByRole("button", { name: "Email me every day" }).click();
  await expect(page.getByText("Done. You will get an email on each day that something waits for you.")).toBeVisible();
  await expect(card.getByText(/You get an email at 08:30/)).toBeVisible();
  await expect(card.getByRole("button", { name: "Email me every day" })).toHaveCount(0);

  // It is the person's own schedule: listed with the others, where it is changed or removed.
  await card.getByRole("link", { name: "Change the time or turn it off" }).click();
  await expect(page.getByText("Approval digest by email").first()).toBeVisible();
});

test("approvals: a person saves their WhatsApp number and turns on the daily message", async ({ browser }) => {
  const page = await onboard(browser, `appr-wa-${Date.now()}@example.test`, "WhatsApp Digest Co", "Main");
  await openPage(page, "Approvals");
  const card = page.getByRole("region", { name: "This list on WhatsApp" });
  await expect(card.getByText(/never what they are/)).toBeVisible();

  // A number needs its country code, and the person's own yes.
  await hydrated(card.getByLabel("Your WhatsApp number"));
  await card.getByLabel("Your WhatsApp number").fill("98765 43210");
  await card.getByRole("checkbox").check();
  await card.getByRole("button", { name: "Save my number" }).click();
  await expect(card.getByText("Write the phone number with its country code, such as +91 98765 43210.")).toBeVisible();
  await card.getByLabel("Your WhatsApp number").fill("+91 98765 43210");
  await card.getByRole("button", { name: "Save my number" }).click();
  await expect(page.getByText("Your WhatsApp number is saved. Choose a time to turn the daily message on.")).toBeVisible();
  // The page shows the number masked from then on.
  await expect(card.getByText(/Your number \+91••••••••10 is saved/)).toBeVisible();

  await hydrated(card.getByLabel("At what time"));
  await card.getByLabel("At what time").fill("07:45");
  await card.getByRole("button", { name: "Message me every day" }).click();
  await expect(page.getByText("Done. You will get a WhatsApp message on each day that something waits for you.")).toBeVisible();
  await expect(card.getByText(/You get a WhatsApp message at 07:45/)).toBeVisible();

  // The button on the message: one value holds both ids; it opens this list for a signed-in person.
  const [, org, brand] = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname)!;
  await page.goto(`/a?to=${org}.${brand}`);
  await expect(page).toHaveURL(new RegExp(`/o/${org}/b/${brand}/approvals$`));
  expect((await page.request.get("/a?to=nonsense", { maxRedirects: 0 })).status()).toBe(404);

  // Removing the number is the person's own off switch.
  const again = page.getByRole("region", { name: "This list on WhatsApp" });
  await again.getByRole("button", { name: "Remove my number" }).click();
  await expect(page.getByText("Your WhatsApp number is removed. No more messages will go to it.")).toBeVisible();
  await expect(again.getByLabel("Your WhatsApp number")).toBeVisible();
});
