import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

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
  await expect(request.getByText("L3: needs a named-role approval")).toBeVisible();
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
