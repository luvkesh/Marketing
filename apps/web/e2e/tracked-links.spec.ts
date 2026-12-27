import { expect, test } from "@playwright/test";

import { freshPage, onboard, openPage } from "./helpers";

test("links & bio page: a link counts its clicks, sends visitors on with its own UTM values, and shows on the link page", async ({
  browser,
  request,
}) => {
  const page = await onboard(browser, `links-${Date.now()}@example.test`, "Hill Stays", "Main");
  await openPage(page, "Links & bio page");
  await expect(page.getByRole("heading", { name: "Links & bio page", exact: true })).toBeVisible();
  await expect(page.getByTestId("link-page-state")).toContainText("Nothing is on it yet");

  const make = page.getByRole("region", { name: "Make a link" });
  // An address that is not a public HTTPS page is refused before anything is saved.
  await make.getByLabel("Name", { exact: true }).fill("Book a stay");
  await make.getByLabel("Where should it lead?").fill("http://hillstays.example/book");
  await make.getByRole("button", { name: "Make link" }).click();
  await expect(make.getByRole("alert")).toContainText("full address of a web page");
  await make.getByLabel("Where should it lead?").fill("hillstays.example/book?room=2");
  await make.getByLabel("Show it on my link page").check();
  await make.getByRole("button", { name: "Make link" }).click();

  const row = page.getByTestId("tracked-link").filter({ hasText: "Book a stay" });
  await expect(row).toContainText("on link page");
  await expect(row).toContainText("Leads to hillstays.example/book");
  await expect(row.getByTestId("tracked-link-clicks")).toHaveText("0");
  const address = await row.getByLabel("Address to share for Book a stay").inputValue();
  expect(address).toMatch(/\/l\/[A-Z2-9]{8}$/);

  // A visitor is sent on to the business's page, with values that name this link.
  const followed = await request.get(new URL(address).pathname, { maxRedirects: 0 });
  expect(followed.status()).toBe(302);
  const target = new URL(followed.headers().location ?? "");
  expect(`${target.origin}${target.pathname}`).toBe("https://hillstays.example/book");
  expect(target.searchParams.get("room")).toBe("2");
  expect(target.searchParams.get("utm_source")).toBe("instagram");
  expect(target.searchParams.get("utm_medium")).toBe("link");
  expect(target.searchParams.get("utm_content")).toMatch(/^[A-Z2-9]{8}$/);
  await expect(async () => {
    await page.reload();
    await expect(page.getByTestId("tracked-link").filter({ hasText: "Book a stay" }).getByTestId("tracked-link-clicks")).toHaveText("1");
  }).toPass({ timeout: 20_000 });

  // The link page needs no sign-in and shows the chosen link as a button.
  const pageAddress = await page.getByLabel("Link page address").inputValue();
  expect(pageAddress).toMatch(/\/l\/[A-Z2-9]{8}$/);
  const visitor = await freshPage(browser);
  await visitor.goto(new URL(pageAddress).pathname);
  await expect(visitor.getByRole("heading", { name: "Main" })).toBeVisible();
  await expect(visitor.getByRole("link", { name: "Book a stay" })).toHaveAttribute("href", address);

  // Archived: its address leads nowhere and it leaves the link page.
  const live = page.getByTestId("tracked-link").filter({ hasText: "Book a stay" });
  await live.getByRole("button", { name: "Archive" }).click();
  // It asks first: the shared address stops working for good. Focus moves to the question,
  // and back to the button after "Keep it" (w1-9).
  await expect(live).toContainText("This cannot be undone");
  await expect(live.getByText(/This cannot be undone/)).toBeFocused();
  await live.getByRole("button", { name: "Keep it" }).click();
  await expect(live.getByRole("button", { name: "Archive" })).toBeFocused();
  await live.getByRole("button", { name: "Archive" }).click();
  await live.getByRole("button", { name: "Yes, archive it" }).click();
  await expect(page.getByTestId("tracked-link").filter({ hasText: "Book a stay" })).toContainText("archived");
  // A closed address sends the visitor to the "This link does not work" page, a real 404 (t2-4).
  const closed = await request.get(new URL(address).pathname, { maxRedirects: 0 });
  expect(closed.status()).toBe(302);
  expect(new URL(closed.headers()["location"] ?? "", "http://x").pathname).toBe("/pay/gone");
  expect((await request.get(new URL(address).pathname)).status()).toBe(404);
  await visitor.reload();
  await expect(visitor.getByText("Nothing here yet")).toBeVisible();
  await visitor.close();
  // A changed address is not found.
  const unknown = await request.get("/l/AAAAAAAA", { maxRedirects: 0 });
  expect(unknown.status()).toBe(302);
  expect((await request.get("/l/AAAAAAAA")).status()).toBe(404);
  expect((await request.get(`/pay/go/${"A".repeat(64)}`, { maxRedirects: 0 })).status()).toBe(302);
  expect((await request.get(`/pay/go/${"A".repeat(64)}`)).status()).toBe(404);
});
