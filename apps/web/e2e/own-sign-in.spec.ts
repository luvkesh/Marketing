import { expect, type Page, test } from "@playwright/test";

/**
 * The app's own sign-in screens on the WorkOS API (MOS_SIGN_IN_MODE=own), against the WorkOS
 * twin on :8020 (mos.iam.workos_twin: two-step sign-in Required, every code 123456). The web
 * server on :3001 has them switched on; the API accepts the twin's session tokens.
 */
const OWN = "http://localhost:3001";
const TWIN = "http://localhost:8020";

function unique(name: string): string {
  return `${name}.${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}@own.example.test`;
}

async function openPopUp(page: Page) {
  await page.goto(`${OWN}/`);
  await page.getByRole("link", { name: "Sign in" }).click();
  const dialog = page.getByRole("dialog", { name: "Welcome to AutoGrow X" });
  await expect(dialog).toBeVisible();
  return dialog;
}

async function signOut(page: Page) {
  await page.context().clearCookies();
}

test("a new account: password, email check, authenticator app, then signed in", async ({ page }) => {
  const email = unique("asha");
  const dialog = await openPopUp(page);
  // The email step sits in the pop-up with the other ways to sign in.
  await expect(dialog.getByRole("link", { name: "Continue with Google" })).toBeVisible();
  await dialog.getByLabel("Email").fill(email);
  await dialog.getByRole("button", { name: "Continue with email" }).click();

  // Password step: no account yet, so create one.
  await expect(dialog.getByLabel("Password")).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Continue with Google" })).toHaveCount(0);
  await dialog.getByRole("button", { name: "New here? Create an account" }).click();
  await dialog.getByLabel("Choose a password").fill("a long secret 1");
  await page.screenshot({ path: "test-results/own-sign-up.png" });
  await dialog.getByRole("button", { name: "Create account" }).click();

  // WorkOS asks to check the email address first.
  await expect(dialog.getByText(`We emailed a code to ${email}`)).toBeVisible();
  // The password just typed is not carried over into the code box, where it would be readable.
  await expect(dialog.getByLabel("Code from the email")).toHaveValue("");
  await dialog.getByLabel("Code from the email").fill("000000");
  await dialog.getByRole("button", { name: "Confirm my email" }).click();
  await expect(dialog.getByText("That code isn't right")).toBeVisible();
  await dialog.getByLabel("Code from the email").fill("123456");
  await dialog.getByRole("button", { name: "Confirm my email" }).click();

  // Then two-step sign-in is set up: scan the QR code, type the app's code.
  await expect(dialog.getByRole("img", { name: /QR code/ })).toBeVisible();
  await page.screenshot({ path: "test-results/own-enrol.png" });
  await dialog.getByLabel("Code from your authenticator app").fill("123456");
  await dialog.getByRole("button", { name: "Turn on two-step and sign in" }).click();
  await page.waitForURL((url) => url.pathname === "/o");
  await expect(page.getByLabel("Company name")).toBeVisible();

  // Signing in again asks for the app's code only (no QR code this time).
  await signOut(page);
  const again = await openPopUp(page);
  await again.getByLabel("Email").fill(email);
  await again.getByRole("button", { name: "Continue with email" }).click();
  await again.getByLabel("Password").fill("wrong password");
  await again.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(again.getByText("That email and password don't match")).toBeVisible();
  await again.getByLabel("Password").fill("a long secret 1");
  // Enter signs in (the email's "Change" button comes first in the form, but is not the default).
  await again.getByLabel("Password").press("Enter");
  await expect(again.getByText("Open your authenticator app")).toBeVisible();
  await expect(again.getByRole("img", { name: /QR code/ })).toHaveCount(0);
  await again.getByLabel("Code from your authenticator app").fill("123456");
  await again.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/o");
});

test("an emailed code instead of a password, and a forgotten password", async ({ page }) => {
  const email = unique("ravi");
  const dialog = await openPopUp(page);
  await dialog.getByLabel("Email").fill(email);
  await dialog.getByRole("button", { name: "Continue with email" }).click();
  await dialog.getByLabel("Password").fill("not my password");
  await dialog.getByRole("button", { name: "Email me a code instead" }).click();
  await expect(dialog.getByText(`We emailed a 6-digit code to ${email}`)).toBeVisible();
  await expect(dialog.getByLabel("Code from the email")).toHaveValue("");
  await dialog.getByLabel("Code from the email").fill("123456");
  await dialog.getByRole("button", { name: "Sign in", exact: true }).click();
  await dialog.getByLabel("Code from your authenticator app").fill("123456");
  await dialog.getByRole("button", { name: "Turn on two-step and sign in" }).click();
  await page.waitForURL((url) => url.pathname === "/o");

  // Forgot password: the email's link opens the page to choose a new one.
  await signOut(page);
  const again = await openPopUp(page);
  await again.getByLabel("Email").fill(email);
  await again.getByRole("button", { name: "Continue with email" }).click();
  await again.getByRole("button", { name: "Forgot password?" }).click();
  await expect(again.getByText("we've emailed it a link")).toBeVisible();
  const { token } = (await (await page.request.get(`${TWIN}/twin/password-resets/${email}`)).json()) as { token: string };
  await page.goto(`${OWN}/sign-in/reset?token=${token}`);
  await page.getByLabel("New password").fill("another long one 2");
  await page.getByRole("button", { name: "Save my new password" }).click();
  await expect(page.getByText("Your new password is saved")).toBeVisible();
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Continue with email" }).click();
  await page.getByLabel("Password").fill("another long one 2");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByLabel("Code from your authenticator app").fill("123456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/o");
});

test("Continue with Google ends on the two-step screen, then signs in", async ({ page }) => {
  const dialog = await openPopUp(page);
  await dialog.getByRole("link", { name: "Continue with Google" }).click();
  // Back from the provider: two-step sign-in is still to do, on the sign-in page.
  await page.waitForURL(`${OWN}/sign-in?**`);
  await page.getByRole("button", { name: /Set up my authenticator app|Sign in/ }).first().waitFor();
  if (await page.getByRole("button", { name: "Set up my authenticator app" }).isVisible()) {
    await page.getByRole("button", { name: "Set up my authenticator app" }).click();
    await page.getByLabel("Code from your authenticator app").fill("123456");
    await page.getByRole("button", { name: "Turn on two-step and sign in" }).click();
  } else {
    await page.getByLabel("Code from your authenticator app").fill("123456");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
  }
  await page.waitForURL((url) => url.pathname === "/o");
});

test("a two-step sign-in on the own screens counts for “Confirm it's you”: inviting an Admin goes through", async ({ page }) => {
  const email = unique("ravi");
  const dialog = await openPopUp(page);
  await dialog.getByLabel("Email").fill(email);
  await dialog.getByRole("button", { name: "Continue with email" }).click();
  await dialog.getByRole("button", { name: "New here? Create an account" }).click();
  await dialog.getByLabel("Choose a password").fill("a long secret 2");
  await dialog.getByRole("button", { name: "Create account" }).click();
  await dialog.getByLabel("Code from the email").fill("123456");
  await dialog.getByRole("button", { name: "Confirm my email" }).click();
  await dialog.getByLabel("Code from your authenticator app").fill("123456");
  await dialog.getByRole("button", { name: "Turn on two-step and sign in" }).click();
  await page.waitForURL((url) => url.pathname === "/o");
  await page.getByLabel("Company name").fill("Own Steps Co");
  await page.getByLabel("First brand").fill("Main");
  await page.getByRole("button", { name: "Create business" }).click();
  await page.waitForURL("**/setup");
  await page.goto(page.url().replace(/\/setup$/, "/team"));
  // Signed in with the authenticator app just now: no second round of signing in.
  const form = page.getByRole("region", { name: "Invite someone" });
  const invitee = unique("admin");
  await form.getByLabel("Email").fill(invitee);
  await form.getByLabel("Role").selectOption("admin");
  await form.getByRole("button", { name: "Create invitation" }).click();
  await expect(form.getByText(`Invitation for ${invitee} created.`)).toBeVisible();
  expect(page.url()).toContain("/team");
});
