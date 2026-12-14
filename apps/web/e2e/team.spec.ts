import { expect, type Browser, type Page, test } from "@playwright/test";

import { onboard } from "./helpers";

/** Opens an invitation link in a fresh browser, signing in with `email` on the way. */
async function openAs(browser: Browser, link: string, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto(link);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/invitations/**");
  return page;
}

async function createInvitation(page: Page, email: string): Promise<string> {
  const form = page.getByRole("region", { name: "Invite someone" });
  await form.getByLabel("Email").fill(email);
  await form.getByRole("button", { name: "Create invitation" }).click();
  await expect(form.getByText(`Invitation for ${email} created.`)).toBeVisible();
  const link = await form.getByLabel("Invitation link").inputValue();
  expect(link).toMatch(/\/invitations\/[^/]+\/[^/?]+\?token=/);
  return link;
}

test("team: invite someone, they accept with the link, then change their role and remove them", async ({ browser }) => {
  const stamp = Date.now();
  const invitee = `teammate-${stamp}@example.test`;
  const owner = await onboard(browser, `team-owner-${stamp}@example.test`, `Crew ${stamp}`, "Main");
  await owner.getByRole("link", { name: "Team", exact: true }).click();
  await expect(owner.getByText("No open invitations")).toBeVisible();

  const link = await createInvitation(owner, invitee);
  await owner.reload();
  const open = owner.getByRole("listitem", { name: `Invitation for ${invitee}` });
  await expect(open.getByText("Marketer")).toBeVisible();
  await expect(open.getByText(/All brands · invited by team-owner-/)).toBeVisible();

  // Someone else who gets the link cannot use it.
  const other = await openAs(browser, link, `someone-else-${stamp}@example.test`);
  await expect(other.getByText(`This invitation is for ${invitee}.`)).toBeVisible();
  await expect(other.getByRole("button", { name: "Accept and join" })).toHaveCount(0);

  const joining = await openAs(browser, link, invitee);
  await expect(joining.getByRole("heading", { name: `Join Crew ${stamp}` })).toBeVisible();
  await expect(joining.getByText("Marketer")).toBeVisible();
  await joining.getByRole("button", { name: "Accept and join" }).click();
  await joining.waitForURL("**/home");
  await expect(joining.getByRole("heading", { name: "Home" })).toBeVisible();
  const home = joining.url();

  // The link works once.
  await joining.goto(link);
  await expect(joining.getByText("This invitation has already been used.")).toBeVisible();

  await owner.reload();
  await expect(owner.getByText("No open invitations")).toBeVisible();
  const row = owner.getByRole("row", { name: invitee });
  await expect(row.getByRole("cell", { name: "Marketer", exact: true })).toBeVisible();
  await row.getByLabel("Role").selectOption("viewer");
  await row.getByRole("button", { name: "Save role" }).click();
  await expect(owner.getByText("Role changed.")).toBeVisible();
  await expect(owner.getByRole("row", { name: invitee }).getByRole("cell", { name: "Viewer", exact: true })).toBeVisible();

  await owner.getByRole("row", { name: invitee }).getByRole("button", { name: "Remove" }).click();
  await expect(owner.getByText("Member removed. They can no longer open this organization.")).toBeVisible();
  const response = await joining.goto(home);
  expect(response?.status()).toBe(404);
});

test("team: a withdrawn invitation link no longer works", async ({ browser }) => {
  const stamp = Date.now();
  const invitee = `withdrawn-${stamp}@example.test`;
  const owner = await onboard(browser, `team-owner2-${stamp}@example.test`, `Crew2 ${stamp}`, "Main");
  await owner.getByRole("link", { name: "Team", exact: true }).click();
  const link = await createInvitation(owner, invitee);
  await owner.reload();
  await owner.getByRole("listitem", { name: `Invitation for ${invitee}` }).getByRole("button", { name: "Withdraw" }).click();
  await expect(owner.getByText("Invitation withdrawn. Its link no longer works.")).toBeVisible();

  const page = await openAs(browser, link, invitee);
  await expect(page.getByText("This invitation was withdrawn or replaced by a newer one. Ask for a new link.")).toBeVisible();
});
