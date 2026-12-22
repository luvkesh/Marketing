import { expect, type Browser, type Page, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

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

test("team: invite someone, they accept with the link, then get their own role on one brand and are removed", async ({ browser }) => {
  const stamp = Date.now();
  const invitee = `teammate-${stamp}@example.test`;
  const owner = await onboard(browser, `team-owner-${stamp}@example.test`, `Crew ${stamp}`, "Main");
  await openPage(owner, "Team");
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
  // The Super Admin makes a role of their own with just the content rights...
  await owner.getByRole("link", { name: "Roles and rights" }).click();
  await expect(owner.getByRole("heading", { name: "Roles and rights" })).toBeVisible();
  const account = owner.getByRole("region", { name: "Account", exact: true });
  await expect(account.getByRole("columnheader", { name: "Super Admin" })).toBeVisible();
  await expect(account.getByRole("row", { name: /Delete the account/ }).getByText("Super Admin only")).toBeVisible();
  const make = owner.getByRole("region", { name: "Make a role" });
  // A starting point ticks its rights and names the role; the person adjusts from there.
  await expect(make.getByLabel("Name it")).toHaveValue("Content writer");
  await make.getByText("Start from scratch").click();
  await expect(make.getByLabel("Name it")).toHaveValue("");
  await make.getByLabel("Name it").fill("Content writer");
  await make.getByText("Make posts, pictures and videos").click();
  await expect(make.getByText("Content writer can do 7 things.")).toBeVisible();
  await make.getByRole("button", { name: "Make role" }).click();
  await expect(owner.getByText("Role made. You can give it to people on the Team page.")).toBeVisible();
  const made = owner.getByRole("listitem", { name: "Content writer" });
  await expect(made.getByText("0 people")).toBeVisible();
  await expect(made.getByText(/See brands · .*Make posts, pictures and videos/)).toBeVisible();
  await owner.getByRole("link", { name: "Back to Team" }).click();

  // ...and gives it to the new member, on one brand only.
  await owner.getByRole("row", { name: invitee }).getByRole("link", { name: "Change rights" }).click();
  const member = owner.getByRole("region", { name: `Change rights for ${invitee}` });
  await member.getByLabel("Role").selectOption({ label: "Content writer" });
  await member.getByText("Only the brands ticked below", { exact: true }).click();
  // Each brand shows its own logo, or its first letter when it has none.
  await expect(member.getByRole("checkbox", { name: "Main" })).toBeVisible();
  await member.getByText("Main", { exact: true }).click();
  await member.getByRole("button", { name: "Save rights" }).click();
  await expect(owner.getByText("Rights and brands saved. They apply from their next click.")).toBeVisible();
  const changed = owner.getByRole("row", { name: invitee });
  await expect(changed.getByRole("cell", { name: "Content writer", exact: true })).toBeVisible();
  await expect(changed.getByRole("cell", { name: "Main", exact: true })).toBeVisible();

  // A role someone holds cannot be retired.
  await owner.getByRole("link", { name: "Roles and rights" }).click();
  const held = owner.getByRole("listitem", { name: "Content writer" });
  await expect(held.getByText("1 person")).toBeVisible();
  await expect(held.getByRole("button", { name: "Retire role" })).toHaveCount(0);
  await owner.getByRole("link", { name: "Back to Team" }).click();

  await owner.getByRole("row", { name: invitee }).getByRole("link", { name: "Change rights" }).click();
  await owner
    .getByRole("region", { name: `Change rights for ${invitee}` })
    .getByRole("button", { name: "Remove from team" })
    .click();
  await expect(owner.getByText("Member removed. They can no longer open this organization.")).toBeVisible();
  const response = await joining.goto(home);
  expect(response?.status()).toBe(404);
});

test("team: a withdrawn invitation link no longer works", async ({ browser }) => {
  const stamp = Date.now();
  const invitee = `withdrawn-${stamp}@example.test`;
  const owner = await onboard(browser, `team-owner2-${stamp}@example.test`, `Crew2 ${stamp}`, "Main");
  await openPage(owner, "Team");
  const link = await createInvitation(owner, invitee);
  await owner.reload();
  await owner.getByRole("listitem", { name: `Invitation for ${invitee}` }).getByRole("button", { name: "Withdraw", exact: true }).click();
  await expect(owner.getByText("Invitation withdrawn. Its link no longer works.")).toBeVisible();

  const page = await openAs(browser, link, invitee);
  await expect(page.getByText("This invitation was withdrawn or replaced by a newer one. Ask for a new link.")).toBeVisible();
});
