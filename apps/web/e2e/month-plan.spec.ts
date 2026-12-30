import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

const monthName = (iso: string) =>
  new Intl.DateTimeFormat("en-IN", {
    timeZone: "UTC",
    month: "long",
    year: "numeric",
  }).format(new Date(`${iso}T00:00:00Z`));

/**
 * The browser tests run without a workflow worker or a live model, so the test helper runs
 * the month plan workflow's own steps with a scripted AI team. Returns the plan's status.
 */
function drafted(page: Page): { status: string; month: string } {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\/calendar\/month-plan\/([^/]+)$/.exec(
    new URL(page.url()).pathname,
  );
  if (!match) throw new Error(`not on a month plan: ${page.url()}`);
  const out = execFileSync(
    "uv",
    [
      "run",
      "python",
      "-m",
      "tests.e2e_month_kit",
      match[1]!,
      match[2]!,
      match[3]!,
    ],
    {
      cwd: path.join(__dirname, "..", "..", "api"),
      encoding: "utf8",
    },
  );
  // The test modules it borrows from may log first; the result is the last line.
  const [status, , month] = (out.trim().split("\n").at(-1) ?? "").split(" ");
  return { status: status ?? "", month: monthName(month ?? "") };
}

test("plan my month: one click drafts ideas, strategy and posts, one approval uses them all", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const page = await onboard(
    browser,
    `month-${Date.now()}@example.test`,
    "Month Works",
    "Main",
  );

  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Bookings");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "Bookings" added.')).toBeVisible();

  // The goal's own page leads to the month plan with that goal chosen.
  await page.getByRole("link", { name: "Bookings" }).first().click();
  await page.getByRole("link", { name: "Plan a month for this goal" }).click();
  await expect(
    page.getByRole("heading", { name: "Plan my month", level: 1 }),
  ).toBeVisible();
  await expect(page.getByRole("radio", { name: /Bookings/ })).toBeChecked();
  await expect(page.getByRole("radio", { name: /Steady/ })).toBeChecked();
  await page.getByRole("radio", { name: /Light/ }).check();
  await page.getByRole("button", { name: "Plan my month" }).click();

  // One click later the month has its own page, with its three parts lined up.
  await page.waitForURL(/\/calendar\/month-plan\/[0-9a-f-]{36}$/);
  const steps = page.getByRole("list", { name: "What your AI team drafts" });
  await expect(steps.getByRole("listitem")).toHaveCount(3);
  await expect(
    steps.getByRole("listitem", { name: "Calendar: Up next" }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Approve everything" }),
  ).toHaveCount(0);

  const kit = drafted(page);
  expect(kit.status).toBe("ready");
  // The page refreshes itself while the AI team works.
  await expect(
    page.getByRole("heading", { name: kit.month, level: 1 }),
  ).toBeVisible();
  await expect(
    steps.getByRole("listitem", { name: "Calendar: Drafted" }),
  ).toBeVisible({ timeout: 20_000 });
  await expect(
    steps.getByRole("listitem", { name: "Strategy: Drafted" }),
  ).toBeVisible();
  // No research yet, so there was nothing to draw ideas from; the rest still ran.
  await expect(
    steps.getByRole("listitem", { name: "Ideas: Not needed" }),
  ).toBeVisible();
  await expect(
    page.getByRole("listitem", { name: "Theme: Trips" }),
  ).toContainText("50%");
  await expect(page.getByRole("listitem", { name: /^Post: / })).toHaveCount(8);
  const first = page.getByRole("listitem", {
    name: "Post: Five weekend trips under three hours away",
  });
  await expect(first).toContainText("Instagram carousel · Trips");
  await expect(
    page.getByRole("listitem", {
      name: "Post: What to pack for a monsoon trek",
    }),
  ).toContainText("Tips");

  // A monthly plan that belongs to a month plan is decided there, not on its own.
  const approve = page.getByRole("region", { name: "Approve everything" });
  await expect(approve).toContainText(
    "Approves the strategy · Adds 8 posts to your calendar.",
  );
  await approve.getByRole("button", { name: "Approve everything" }).click();
  await expect(page.getByText("Your month is set.")).toBeVisible();
  await expect(page.getByRole("status")).toContainText(
    "8 posts are on your calendar and the strategy is approved.",
  );
  // Its posts are written ahead at once, to approve together in the month review.
  await expect(
    page.getByRole("link", { name: "Review and approve its posts" }),
  ).toHaveAttribute("href", /\/calendar\/month-review\/\d{4}-\d{2}$/);
  await expect(
    page.getByRole("region", { name: "Approve everything" }),
  ).toHaveCount(0);

  // The posts are real calendar entries now.
  await first
    .getByRole("link", { name: "Five weekend trips under three hours away" })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "Five weekend trips under three hours away",
    }),
  ).toBeVisible();

  // The month is listed where it was asked for, and from the monthly plans page.
  await openPage(page, "Calendar");
  await page.waitForURL(/\/calendar$/);
  await page.getByRole("link", { name: "All monthly plans" }).click();
  await page.getByRole("link", { name: /Plan my month/ }).click();
  await expect(
    page.getByRole("link", { name: `${kit.month}, Approved` }),
  ).toBeVisible();
});
