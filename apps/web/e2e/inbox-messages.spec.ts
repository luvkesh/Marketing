import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

function day(offset: number): string {
  return new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
}

/** First Hello part 4: Instagram private messages on a practice account come into the Inbox
 * under Private messages, follow the platform filter, and open as a whole chat. */
test("inbox: private messages, the platform filter and the chat", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `dm-${stamp}@example.test`, "Chat Labs", "Main");
  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: "Simulated Instagram" });
  await page.getByLabel("Display name").fill("Hills page");
  await page.getByLabel("Account ID").fill(`ig-dm-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('Simulated Instagram account "Hills page" connected.')).toBeVisible();
  const account = page.getByRole("region", { name: "Hills page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("Data").selectOption("messages");
  await account.getByLabel("From").fill(day(-20));
  await account.getByLabel("To").fill(day(0));
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced/)).toBeVisible();

  await openPage(page, "Inbox");
  await page.getByRole("link", { name: /^Private messages/ }).click();
  await expect(page).toHaveURL(/kind=message/);
  const items = page.getByTestId("inbox-item");
  await expect(items.first()).toBeVisible();
  await expect(items.first()).toContainText("Instagram");
  await expect(items.first().getByTestId("inbox-chat-window")).toBeVisible();
  // No reply box yet: answers come with First Hello's message switches.
  await expect(items.first().getByRole("button", { name: /^Send/ })).toHaveCount(0);

  await page.getByTestId("inbox-platforms").getByRole("link", { name: "Facebook" }).click();
  await expect(page).toHaveURL(/platform=facebook/);
  await expect(page).toHaveURL(/kind=message/);
  await expect(items).toHaveCount(0);
  await page.getByTestId("inbox-platforms").getByRole("link", { name: "Instagram" }).click();
  await expect(items.first()).toBeVisible();

  await items.first().getByRole("link", { name: "Open the chat" }).click();
  await expect(page.getByRole("heading", { name: /^Chat with / })).toBeVisible();
  await expect(page.getByTestId("chat-lines").locator("li").first()).toHaveAttribute("data-side", "customer");
  await expect(page.getByText("Practice data")).toBeVisible();

  await openPage(page, "Comments & messages");
  await page.getByTestId("community-kinds").getByRole("link", { name: "Private messages" }).click();
  await expect(page).toHaveURL(/kind=messages/);
});
