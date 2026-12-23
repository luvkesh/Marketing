import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

/** Answers Google's sign-in page in the browser, so no test reaches Google. */
async function fakeGoogle(page: Page): Promise<() => URL> {
  let seen: URL | undefined;
  await page.route("https://accounts.google.com/**", (route) => {
    seen = new URL(route.request().url());
    return route.fulfill({ contentType: "text/html", body: "<h1>Google sign-in (test)</h1>" });
  });
  return () => {
    if (!seen) throw new Error("the browser was not sent to Google");
    return seen;
  };
}

async function startGa4SignIn(page: Page, integrations: string, authorize: () => URL): Promise<URL> {
  await page.goto(integrations);
  await page.getByRole("button", { name: "Connect Google Analytics 4" }).click();
  await expect(page.getByRole("heading", { name: "Google sign-in (test)" })).toBeVisible();
  return authorize();
}

test("platform sign-in: sent to Google with PKCE, a refusal and a forged return store nothing", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `signin-${stamp}@example.test`, "Lumen Travel", "Main");
  const authorize = await fakeGoogle(page);
  const integrations = page.url().replace(/\/home$/, "/integrations");

  const asked = await startGa4SignIn(page, integrations, authorize);
  expect(asked.origin + asked.pathname).toBe("https://accounts.google.com/o/oauth2/v2/auth");
  const query = Object.fromEntries(asked.searchParams);
  expect(query).toMatchObject({
    client_id: "e2e-client.apps.googleusercontent.com",
    redirect_uri: "http://localhost:3000/integrations/callback",
    response_type: "code",
    // openid: the answer then says whose Google Account granted it.
    scope: "https://www.googleapis.com/auth/analytics.readonly openid",
    code_challenge_method: "S256",
    access_type: "offline",
  });
  expect(query.state?.length ?? 0).toBeGreaterThanOrEqual(32);

  // The person declines at Google; Google sends them back with an error.
  await page.goto(`/integrations/callback?state=${encodeURIComponent(query.state!)}&error=access_denied`);
  await expect(page.getByRole("heading", { name: "Connect Google Analytics 4 accounts" })).toBeVisible();
  await expect(page.getByText("You did not allow access, so nothing was connected.")).toBeVisible();
  // The answer was delivered once; the same link again just returns to the start.
  await page.goto(`/integrations/callback?state=${encodeURIComponent(query.state!)}&error=access_denied`);
  await page.waitForURL("**/o");

  // A return carrying another state is refused and ends that sign-in.
  await startGa4SignIn(page, integrations, authorize);
  await page.goto(`/integrations/callback?state=${"x".repeat(43)}&code=4%2Fforged`);
  await expect(page.getByText("This sign-in link was not valid, so it was stopped.")).toBeVisible();
  await page.getByRole("link", { name: "Back to connected accounts" }).first().click();
  await expect(page.getByText("No accounts connected")).toBeVisible();
});

/** Google cannot be reached from a test: complete the sign-in with its answers recorded. */
function completeAtGoogle(page: Page, state: string): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  return execFileSync("uv", ["run", "python", "-m", "tests.e2e_complete_sign_in", match[1]!, match[2]!, state], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  }).trim();
}

test("platform sign-in: choose properties to connect from one Google sign-in", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `pick-${stamp}@example.test`, "Harbour Stays", "Main");
  const authorize = await fakeGoogle(page);
  const integrations = page.url().replace(/\/home$/, "/integrations");
  const asked = await startGa4SignIn(page, integrations, authorize);

  await page.goto(integrations);
  const signIn = completeAtGoogle(page, asked.searchParams.get("state")!);
  await page.goto(`${integrations}/sign-ins/${signIn}`);
  await expect(page.getByText(/^Signed in with Google\. You can connect accounts from this sign-in until/)).toBeVisible();
  const main = page.getByRole("region", { name: "Main site choice" });
  const blog = page.getByRole("region", { name: "Blog choice" });
  await expect(main.getByText("Account: E2E Travel", { exact: true })).toBeVisible();
  await expect(main.getByText("ID properties/2001")).toBeVisible();
  // Several accounts: one press can connect them all; this test picks one instead.
  await expect(page.getByRole("button", { name: "Connect all 2" })).toBeVisible();
  await main.getByRole("button", { name: "Connect" }).click();
  // Once connected, the choice shows it instead of the button.
  await expect(main.getByText("Connected", { exact: true })).toBeVisible();
  await expect(main.getByRole("button", { name: "Connect" })).toHaveCount(0);
  await expect(main.getByText("Main site is connected. Its numbers are read automatically every few hours.")).toBeVisible();
  await expect(blog.getByRole("button", { name: "Connect" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Connect all/ })).toHaveCount(0);

  // On Integrations it is a live account that the worker reads on its schedule.
  await page.getByRole("link", { name: "Back to connected accounts" }).click();
  const account = page.getByRole("region", { name: "Main site account" });
  await expect(account.getByText("Connected", { exact: true })).toBeVisible();
  await expect(account.getByText("Google Analytics 4")).toBeVisible();
  await expect(account.getByText("Demo data")).toHaveCount(0);
  await expect(account.getByText("Numbers are read automatically every few hours.")).toBeVisible();
  await expect(account.getByText("Sync numbers")).toHaveCount(0);
});
