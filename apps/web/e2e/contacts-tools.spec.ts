import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

const CONTACTS = [
  "email,phone,name,tags,email_opt_in_at,consent_evidence,notice_version",
  "asha.rao@example.test,+919876543210,Asha Rao,goa,2026-12-01,Newsletter box,2026-12",
  "kabir@travel.test,,Kabir Singh,goa,,,",
  "meera@example.test,,Meera Iyer,,2026-12-02,Event sign-up sheet,2026-12",
  "zoya@example.test,,Zoya Khan,,,,",
].join("\n");

test("contacts: search, tag several at once, download the list, and see one person's timeline with orders", async ({
  browser,
}) => {
  test.setTimeout(90_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `people-${stamp}@example.test`, "People Co", "Main");

  await openPage(owner, "Contacts");
  await owner.waitForURL(/\/contacts$/);
  await hydrated(owner.getByRole("button", { name: "Import a file" }));
  await owner.getByRole("button", { name: "Import a file" }).click();
  const file = owner.getByRole("dialog", { name: "Import a CSV file" });
  await file.getByLabel("CSV file", { exact: true }).setInputFiles({
    name: "contacts.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(CONTACTS),
  });
  await file.getByRole("button", { name: "Import" }).click();
  await expect(file.getByText("Imported 4 rows.")).toBeVisible();
  await owner.reload();
  await expect(owner.getByTestId("contacts-matched")).toHaveText("4 contacts");

  // Part of a name, part of an email, digits of a phone number, who can be reached.
  const search = owner.getByRole("search");
  await hydrated(search.getByLabel("Search"));
  await search.getByLabel("Search").fill("rao");
  await search.getByRole("button", { name: "Search" }).click();
  await expect(owner.getByTestId("contacts-matched")).toHaveText("1 contact match");
  await expect(owner.getByTestId("contacts")).toContainText("Asha Rao");
  await owner.goto(`${new URL(owner.url()).pathname}?q=98765`);
  await expect(owner.getByTestId("contacts")).toContainText("Asha Rao");
  await owner.goto(`${new URL(owner.url()).pathname}?reach=no-email`);
  await expect(owner.getByTestId("contacts-matched")).toHaveText("2 contacts match");
  await expect(owner.getByTestId("contacts")).toContainText("Kabir Singh");
  await expect(owner.getByTestId("contacts")).toContainText("Zoya Khan");

  // Everyone who cannot be emailed yet gets a tag, without ticking them one by one.
  await hydrated(owner.getByLabel("Tag names"));
  await owner.getByLabel("On", { exact: true }).selectOption({ label: "All 2 that match" });
  await owner.getByLabel("Tag names").fill("Needs consent");
  await owner.getByRole("button", { name: "Apply" }).click();
  await expect(owner.getByText("Tags changed on 2 contacts.")).toBeVisible();
  // Then one ticked contact loses a tag.
  await owner.goto(`${new URL(owner.url()).pathname}?tag=goa`);
  await hydrated(owner.getByLabel("Choose Kabir Singh"));
  await owner.getByLabel("Choose Kabir Singh").check();
  await owner.getByLabel("Change", { exact: true }).selectOption("remove");
  await owner.getByLabel("Tag names").fill("goa");
  await owner.getByRole("button", { name: "Apply" }).click();
  await expect(owner.getByText("Tags changed on 1 contact.")).toBeVisible();
  await owner.goto(`${new URL(owner.url()).pathname}?tag=needs+consent`);
  await expect(owner.getByTestId("contacts-matched")).toHaveText("2 contacts match");

  // The list downloads as a file the import reads.
  await owner.goto(new URL(owner.url()).pathname);
  const download = owner.waitForEvent("download");
  await owner.getByTestId("contacts-export").click();
  const saved = await (await download).path();
  const csv = readFileSync(saved, "utf8");
  expect(csv.split("\r\n")[0]).toContain("email,phone,name,tags,email_opt_in_at");
  expect(csv).toContain("asha.rao@example.test,+919876543210,Asha Rao,goa");
  expect(csv).toContain("needs consent");

  // Orders that name Asha's email address show on her timeline.
  await openPage(owner, "Sales");
  await owner.waitForURL(/\/sales$/);
  const orders = owner.getByRole("region", { name: "Import a CSV file" });
  await hydrated(orders.getByRole("button", { name: "Import" }));
  await orders.getByLabel("CSV file", { exact: true }).setInputFiles({
    name: "orders.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      "order_id,ordered_at,currency,value,email\nB-1,2026-12-10,INR,4500,Asha.Rao@example.test\nB-2,2026-12-12,INR,1200,asha.rao@example.test\nB-3,2026-12-12,INR,999,someone@else.test\n",
    ),
  });
  await orders.getByRole("button", { name: "Import" }).click();
  await expect(orders.getByText("Read 3 rows.")).toBeVisible();

  await openPage(owner, "Contacts");
  await owner.getByRole("link", { name: "Asha Rao" }).click();
  await owner.waitForURL(/\/contacts\/[0-9a-f-]+$/);
  await expect(owner.getByTestId("contact-orders")).toContainText("2 orders");
  await expect(owner.getByTestId("contact-orders")).toContainText("₹5,700.00");
  const timeline = owner.getByTestId("contact-timeline");
  await expect(timeline).toContainText("Placed an order");
  await expect(timeline).toContainText("Agreed to marketing on email");
  await expect(timeline).toContainText("Became a contact");
});
