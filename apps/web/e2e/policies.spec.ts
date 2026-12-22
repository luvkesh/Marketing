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

test("policy rules: a rule on trial run only records, enforced it blocks, and each change is a version", async ({ browser }) => {
  const page = await onboard(browser, `policies-${Date.now()}@example.test`, "Rules Co", "Main");
  await openPage(page, "Rules");
  const current = page.getByRole("region", { name: "Current rules" });
  await expect(current.getByText("No rules yet")).toBeVisible();

  // Add a rule: choose the check, fill it in, read it back in words, then save.
  await page.getByRole("link", { name: "Add a rule" }).click();
  const editor = page.getByRole("region", { name: "Add a rule" });
  await editor.getByLabel("Content mentions certain words").check();
  await editor.getByRole("button", { name: "Next" }).click();
  await editor.getByLabel("Description").fill("Never promise guaranteed returns");
  await editor.getByLabel("Words or phrases").fill("guaranteed\nrisk-free");
  await editor.getByLabel("When it matches").selectOption({ label: "Block it" });
  await expect(editor.getByLabel("Mode")).toHaveValue("dry_run");
  await editor.getByRole("button", { name: "Review" }).click();
  const review = page.getByRole("region", { name: "Review" });
  await expect(review).toContainText("Content mentions “guaranteed”, “risk-free”");
  await expect(review).toContainText("every action · every department · every channel · every brand");

  // A new version needs a recent second factor.
  await review.getByRole("button", { name: "Save rule" }).click();
  await expect(review.getByText("Confirm it's you with your sign-in code, then press “Save rule” again. Nothing was changed.")).toBeVisible();
  await review.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("135790");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/policies\?/);
  await page.getByRole("region", { name: "Review" }).getByRole("button", { name: "Save rule" }).click();
  await expect(page.getByText("Saved as version 1.")).toBeVisible();
  const rule = current.getByRole("listitem", { name: "Never promise guaranteed returns" });
  await expect(rule).toContainText("Trial run");

  // On trial run the gateway decides as before and records what the rule would have done.
  expect(agentPublishes(page, "Guaranteed returns on every trip")).toBe("needs_approval");
  await page.reload();
  await expect(page.getByRole("region", { name: "Trial-run results" })).toContainText(
    "Would deny: Never promise guaranteed returns",
  );

  // Enforced, the same post is refused.
  await rule.getByRole("button", { name: "Enforce" }).click();
  await expect(page.getByText("Saved as version 2.")).toBeVisible();
  await expect(rule).toContainText("Enforced");
  expect(agentPublishes(page, "Guaranteed returns on every trip")).toBe("deny");

  // Changing keeps the rule's id, which past decisions name.
  await rule.getByRole("link", { name: "Change" }).click();
  const change = page.getByRole("region", { name: "Change a rule" });
  await expect(change.getByLabel("Words or phrases")).toHaveValue("guaranteed\nrisk-free");
  await change.getByLabel("Description").fill("No guaranteed returns, ever");
  await change.getByRole("button", { name: "Review" }).click();
  await page.getByRole("region", { name: "Review" }).getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved as version 3.")).toBeVisible();
  const renamed = current.getByRole("listitem", { name: "No guaranteed returns, ever" });
  // The id that decisions name is a detail, one click away.
  await renamed.getByRole("button", { name: "Show details" }).click();
  await expect(renamed).toContainText("rule:never-promise-guaranteed-returns");

  await renamed.getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("Saved as version 4.")).toBeVisible();
  await expect(current.getByText("No rules yet")).toBeVisible();
  // Earlier versions are folded away until asked for.
  await page.getByRole("button", { name: "Show version history" }).click();
  const versions = page.getByRole("region", { name: "Versions" });
  await expect(versions.getByRole("row")).toHaveCount(5);
  await expect(versions).toContainText("Added “Never promise guaranteed returns”");
  await expect(versions).toContainText("Enforced “Never promise guaranteed returns”");
  await expect(versions).toContainText("Changed “No guaranteed returns, ever”");
  await expect(versions).toContainText("Removed “No guaranteed returns, ever”");

  // An earlier version, compared with now, and restored as a new version.
  await versions.getByRole("link", { name: "v2", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Rules, version 2" })).toBeVisible();
  const old = page.getByRole("region", { name: "Rules in version 2" }).getByRole("listitem", {
    name: "Never promise guaranteed returns",
  });
  await expect(old).toContainText("Enforced");
  await expect(old).toContainText("Not in the current version");
  const compared = page.getByRole("region", { name: "Compared with now" });
  await expect(compared).toContainText("The current version is 4. Restoring it would bring back 1 rule.");
  await compared.getByRole("button", { name: "Restore version 2" }).click();
  await expect(page.getByText("Saved as version 5.")).toBeVisible();
  await expect(current.getByRole("listitem", { name: "Never promise guaranteed returns" })).toContainText("Enforced");
  await page.getByRole("button", { name: "Show version history" }).click();
  await expect(versions).toContainText("Restored version 2");
  expect(agentPublishes(page, "Guaranteed returns on every trip")).toBe("deny");
  await versions.getByRole("link", { name: "v5", exact: true }).click();
  await expect(page.getByText("This is the current version.")).toBeVisible();
});
