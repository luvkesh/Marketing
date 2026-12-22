import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** An agent asks to publish through the real Action Gateway (apps/api/tests/e2e_seed_approval.py). */
function agentPublishes(page: Page, text: string): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  return execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_approval", match[1]!, match[2]!, text], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  }).trim();
}

test("pauses: a pause stops agents at once and lifting it needs a second factor", async ({ browser }) => {
  const page = await onboard(browser, `pauses-${Date.now()}@example.test`, "Brakes Co", "Main");
  await expect(page.getByRole("link", { name: "Pause status: AI is on" })).toBeVisible();
  await openPage(page, "Pause");
  const active = page.getByRole("region", { name: "Active pauses" });
  await expect(active.getByText("Nothing is paused")).toBeVisible();

  // Pausing one department or channel is the finer choice, one click away.
  await page.getByRole("button", { name: "Pause only part of the work" }).click();
  const department = page.getByRole("region", { name: "Pause a department" });
  await department.getByLabel("Department").selectOption({ label: "Social posts" });
  await department.getByLabel("Reason").fill("Wrong tone in posts");
  await department.getByRole("button", { name: "Pause department" }).click();
  await expect(page.getByText("Paused. Nothing new starts there from now on.")).toBeVisible();
  await expect(active.getByRole("listitem", { name: "Social posts department in Main" })).toContainText("Wrong tone in posts");
  await expect(active.getByRole("listitem", { name: "Social posts department in Main" })).toContainText(
    "Not paused on the ad platforms",
  );
  await expect(page.getByRole("link", { name: "Pause status: Partly paused: 1 pause" })).toBeVisible();

  // The gateway refuses an agent's post straight away.
  expect(agentPublishes(page, "Launch day!")).toBe("deny");

  const organization = page.getByRole("region", { name: "Pause the organization" });
  await organization.getByLabel("Reason").fill("Incident review");
  await organization.getByLabel("Also pause the ad campaigns").check();
  await organization.getByRole("button", { name: "Pause organization" }).click();
  await expect(page.getByRole("link", { name: "Pause status: Paused: whole organization" })).toBeVisible();
  await expect(active.getByRole("listitem", { name: "Whole organization" })).toContainText(
    "Also paused on the ad platforms",
  );

  // Lifting it lets agents act again: confirm with a second factor first.
  const whole = active.getByRole("listitem", { name: "Whole organization" });
  await whole.getByRole("button", { name: "Lift this pause" }).click();
  await expect(whole.getByText("Confirm it's you with your sign-in code, then press “Lift this pause” again. Nothing was changed.")).toBeVisible();
  await whole.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/pauses(\?|$)/);
  await active.getByRole("listitem", { name: "Whole organization" }).getByRole("button", { name: "Lift this pause" }).click();
  await expect(page.getByText("Pause lifted. The AI can act there again, within its permissions.")).toBeVisible();
  await expect(active.getByRole("listitem", { name: "Whole organization" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Pause status: Partly paused: 1 pause" })).toBeVisible();
});
