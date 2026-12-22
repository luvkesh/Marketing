/**
 * A helper for the Academy fixtures (not a fixture itself): the owner invites a marketer and
 * she joins, through the app's own Team page and invitation link, as content-studio does.
 * The invitation page sometimes asks its person to sign in again and sometimes goes straight
 * to "Accept and join" (she is signed in already), so this waits for either.
 */

/** Invites `email` as a marketer on the owner's page; returns her signed-in page. */
export async function joinAsMarketer(ctx, base, email) {
  const { page } = ctx;
  await page.goto(`${base}/team`);
  const invite = page.getByRole("region", { name: "Invite someone" });
  await invite.getByLabel("Email").fill(email);
  await invite.getByLabel("Role").selectOption("marketer");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await invite.getByText(`Invitation for ${email} created.`).waitFor();
  const link = await invite.getByLabel("Invitation link").inputValue();

  const writer = await ctx.as(email);
  const again = writer.getByLabel("Email", { exact: true });
  const accept = writer.getByRole("button", { name: "Accept and join" });
  for (let attempt = 0; ; attempt += 1) {
    await writer.goto(link);
    try {
      await again.or(accept).first().waitFor({ timeout: 20_000 });
      break;
    } catch (err) {
      if (attempt >= 2) throw err;
    }
  }
  if (await again.isVisible()) {
    await again.fill(email);
    await writer.getByRole("button", { name: "Sign in" }).click();
    await writer.waitForURL("**/invitations/**");
  }
  await accept.click();
  await writer.waitForURL("**/home");
  return writer;
}
