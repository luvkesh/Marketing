import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

function brandOf(page: Page): [string, string] {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  return [match[1]!, match[2]!];
}

/** Runs a python helper in apps/api and returns what it printed last, as JSON. */
function helper(module: string, ...args: string[]): Record<string, unknown> {
  const out = execFileSync("uv", ["run", "python", "-m", module, ...args], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, unknown>;
}

/**
 * Browser tests run no worker, so nothing reaches WhatsApp from here: the helpers approve
 * the template on the simulated account (tests/e2e_whatsapp.py), add sample contacts who
 * agreed to WhatsApp messages with a budget, and send the queued broadcasts and read Meta's
 * statuses back as the workflow and the account's sync would (tests/e2e_whatsapp_broadcast.py).
 */
test("whatsapp broadcasts: the most it can cost is held before sending, and the budget settles as Meta reports", async ({
  browser,
}) => {
  // Two people sign up, content is approved and three Python helpers start (each a fresh
  // `uv run`): on CI this ran past the default 60 s and was cut off mid-check.
  test.setTimeout(120_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `wa-bc-${stamp}@example.test`, "Chat Co", "Main");
  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated WhatsApp" });
  await owner.getByLabel("Display name").fill("Fares line");
  await owner.getByLabel("Account ID").fill(`waba-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText(/"Fares line" connected\./)).toBeVisible();

  // An approved template made from approved content.
  await planEntry(owner, "Monsoon fares", "WhatsApp broadcast", dayFromNow(30));
  const writer = await marketer(browser, owner, `writer-${stamp}@example.test`);
  const adaptation = await approvedAdaptation(owner, writer, "Five hill stations within two hours of the city, from 2,499 rupees.");
  await writer.goto(adaptation);
  await writer.getByRole("region", { name: "WhatsApp templates" }).getByRole("link", { name: "Submit as a template" }).click();
  await writer.waitForURL(/\/whatsapp\?adaptation=/);
  const submit = writer.getByRole("region", { name: "Submit a template" });
  await submit.getByLabel("Template name").fill("monsoon_fares");
  await submit.getByRole("button", { name: "Submit for Meta's review" }).click();
  await writer.waitForURL(/\/whatsapp\/[0-9a-f-]+$/);
  const [org, brand] = brandOf(writer);
  expect(helper("tests.e2e_whatsapp", org, brand)).toMatchObject({ monsoon_fares: "approved" });
  expect(helper("tests.e2e_whatsapp_broadcast", "seed", org, brand)).toEqual({ contacts: 5, budgets: 1 });

  // Write it: nothing is sent yet, and the page says whom it reaches and the most it can cost.
  await writer.getByRole("link", { name: "All templates" }).click();
  await writer.getByRole("link", { name: "Broadcasts", exact: true }).click();
  await expect(writer.getByText("No broadcast yet")).toBeVisible();
  const form = writer.getByRole("region", { name: "Write a broadcast" });
  await form.getByLabel("Name", { exact: true }).fill("Monsoon fares");
  await form.getByLabel("Template").selectOption({ label: "monsoon_fares (English, marketing)" });
  await form.getByRole("button", { name: "Write broadcast" }).click();
  await writer.waitForURL(/\/whatsapp\/broadcasts\/[0-9a-f-]+$/);
  await expect(writer.getByTestId("broadcast-status")).toHaveText("Draft");
  await expect(writer.getByText("Simulated WhatsApp, sample contacts")).toBeVisible();
  await expect(writer.getByTestId("broadcast-audience")).toHaveText("Goes to 5 people who agreed to WhatsApp messages now.");
  await expect(writer.getByTestId("broadcast-most")).toHaveText(
    /^It can cost at most ₹[\d,.]+, held in your budgets before anything goes\.$/,
  );

  // The Action Gateway allows it once, with the most it can cost held in the budget.
  await writer.getByRole("button", { name: "Send broadcast" }).click();
  await expect(writer.getByText("Queued for 5 people. It goes out in batches.")).toBeVisible();
  await expect(writer.getByTestId("broadcast-status")).toHaveText("Queued");
  await expect(writer.getByTestId("cost-held")).toHaveText(/^₹[\d,.]+ \(most it can be\)$/);
  const held = (await writer.getByTestId("cost-held").textContent())!.split(" ")[0]!;
  await expect(writer.getByTestId("cost-counted")).toHaveText(`${held} (most it can be)`);

  // Sent, and Meta's statuses read: three delivered, one not, one with nothing reported yet.
  expect(helper("tests.e2e_whatsapp_broadcast", "send", org, brand)).toEqual({ "Monsoon fares": "sent" });
  await writer.reload();
  await expect(writer.getByTestId("broadcast-status")).toHaveText("Sent");
  await expect(writer.getByTestId("broadcast-counts")).toHaveText("5: 2 read, 1 delivered (not read), 1 sent (no report yet), 1 not delivered");
  await expect(writer.getByTestId("cost-charged")).toHaveText(/from Meta's reports and rates|Not known yet/);
  await expect(writer.getByTestId("cost-counted")).not.toHaveText(`${held} (most it can be)`);
  await expect(writer.getByTestId("cost-note")).toHaveText(
    "1 message may still be delivered and charged; the budgets count the most it can cost until then.",
  );
  await expect(writer.getByTestId("recipients").getByRole("row")).toHaveCount(6);

  // The budget counts the lowered amount, with what was held struck through.
  await openPage(owner, "Budgets");
  await owner.getByRole("link", { name: "Messaging", exact: true }).first().click();
  await owner.waitForURL(/\/budgets\/[0-9a-f-]+$/);
  const reservations = owner.getByRole("region", { name: "Money set aside" });
  await expect(reservations.getByText("Lowered to what can still be charged")).toBeVisible();
  await expect(reservations.getByText(held)).toBeVisible();

  // The list shows it.
  await writer.getByRole("link", { name: "All broadcasts" }).click();
  await expect(writer.getByTestId("whatsapp-broadcasts").getByRole("listitem")).toHaveCount(1);
  await expect(writer.getByTestId("whatsapp-broadcasts")).toContainText("Sent");
});
