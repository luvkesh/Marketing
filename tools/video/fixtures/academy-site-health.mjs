/**
 * For the Academy lessons on being found in search (11.01, 11.02): the course's business with
 * its goal and Priya (academy-may-team), its website added on the Website page through a
 * practice website editor (Simulated WordPress), and one read of the site with its health
 * check. The read and the check run as the app's own workflows would, on a stand-in site
 * (tests/e2e_site_audit.py; FORMAT.md, "Fixtures"): three pages are listed, one answers an
 * error, the home page links to it, and one page has no description for search results.
 * A later `py` step with "fixed" reads the site again with all three repaired.
 */
import { fixture as mayTeam } from "./academy-may-team.mjs";

export const SITE = "Sunrise Holidays website";
export const ACCOUNT = "sunriseholidays";
export const DOMAIN = `${ACCOUNT}.wordpress.simulated.invalid`;

export async function fixture(ctx) {
  const made = await mayTeam(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  // The practice website editor, on Connected accounts.
  await page.goto(`${base}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: "Simulated WordPress" });
  await page.getByLabel("Display name").fill(SITE);
  await page.getByLabel("Account ID").fill(ACCOUNT);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText(`"${SITE}" connected.`).first().waitFor();

  // The site itself, on Website.
  await page.goto(`${base}/website`);
  await page.getByLabel("Name", { exact: true }).fill(SITE);
  await page.getByRole("button", { name: "Add site" }).click();
  await page.waitForURL(/\/website\/[0-9a-f-]+$/);
  const site = new URL(page.url()).pathname.split("/").pop();

  // One read of the site and its health check.
  ctx.py("tests/e2e_site_audit.py", made.org, made.brand, DOMAIN);

  await page.goto(`${base}/home`);
  return { ...made, site };
}
