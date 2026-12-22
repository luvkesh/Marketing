/**
 * For the Academy lesson on rising topics (05.02): the demo business with two weeks of sample
 * Search Console searches, so Trends has measured signals to show, and festivals ahead, so
 * the Studio's "Caught for you" has tiles. Everything goes through the app's own screens,
 * apart from the searches, which the e2e helper stores as a Search Console sync would
 * (FORMAT.md, "Fixtures").
 *
 * The helper's sample rows are those of the trends tests (tests/test_trends.py): one of them
 * is a search for another brand's name. It is added to Search terms here, so Trends leaves it
 * out the way it leaves out searches for the brand's own name.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

/** Names whose searches Trends leaves out. */
const NAMES = ["Sunrise Holidays", "aertrip"];

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  await page.goto(`${base}/research/search-queries`);
  for (const name of NAMES) {
    await page.getByLabel("Your name as people search it").fill(name);
    await page.getByRole("button", { name: "Add name" }).click();
    await page.getByText(`Search term "${name.toLowerCase()}" added.`).waitFor();
  }

  // The trends helper needs a site: a practice WordPress account, then the site itself.
  await page.goto(`${base}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: "Simulated WordPress" });
  await page.getByLabel("Display name").fill("Sunrise Holidays site");
  await page.getByLabel("Account ID").fill(`wp-sunrise-${Date.now()}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText('Simulated WordPress account "Sunrise Holidays site" connected.').waitFor();
  await page.goto(`${base}/website`);
  await page.getByLabel("Name", { exact: true }).fill("Sunrise Holidays site");
  await page.getByRole("button", { name: "Add site" }).click();
  await page.waitForURL(/\/website\/[0-9a-f-]+$/);

  // Two weeks of searches, and the trends found from them in code.
  ctx.py("tests/e2e_trends.py", "seed", made.org, made.brand);

  // Festivals and seasons ahead, for "Caught for you".
  await page.goto(`${base}/festivals`);
  await page.getByRole("button", { name: /^Add .*\(\d+\)$/ }).first().click();
  await page.getByText("Starter date").first().waitFor();

  await page.goto(`${base}/home`);
  return made;
}
