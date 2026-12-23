import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

/** Browser tests run no worker: publish the approved post on many simulated pages, read their numbers and score them. */
function seedHeroPosts(page: Page, adaptationUrl: string): { posts: number; candidates: number } {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  const adaptation = /\/studio\/adaptations\/([^/?]+)/.exec(new URL(adaptationUrl).pathname);
  if (!match || !adaptation) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_hero", match[1]!, match[2]!, adaptation[1]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as { posts: number; candidates: number };
}

test("hero posts: posts doing better than usual, why in plain words, a new post like one, and an ad started from one", async ({ browser }) => {
  test.setTimeout(240_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `hero-owner-${stamp}@example.test`, "Hero Co", "Main");
  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));
  const writer = await marketer(browser, owner, `hero-writer-${stamp}@example.test`);
  const adaptationUrl = await approvedAdaptation(owner, writer, "Escape to the hills this monsoon. #monsoon");

  await openPage(owner, "Results");
  await owner.getByRole("link", { name: "Posts doing better than usual" }).click();
  await expect(owner.getByRole("heading", { name: "Posts doing better than usual" })).toBeVisible();
  await expect(owner.getByText("No posts to compare yet")).toBeVisible();

  const seeded = seedHeroPosts(owner, adaptationUrl);
  expect(seeded.posts).toBeGreaterThanOrEqual(21);
  expect(seeded.candidates).toBeGreaterThan(0);
  await owner.reload();
  const heroes = owner.getByTestId("hero-candidates").getByTestId("hero-post");
  await expect(heroes).toHaveCount(seeded.candidates);
  const first = heroes.first();
  await expect(first.getByText("Hero candidate")).toBeVisible();
  await expect(first.getByText("Demo data", { exact: true }).first()).toBeVisible();
  const why = first.getByTestId("hero-why").first();
  await expect(why).toHaveText("Doing much better than your usual LinkedIn posts");
  await expect(why).toHaveAttribute("title", /robust z-score/);
  // Each part of the score with its weight; sales are not measured yet, so not counted.
  await first.getByText("How it was scored").click();
  await expect(first.getByTestId("hero-component")).toHaveCount(6);
  await expect(first.getByTestId("hero-component").filter({ hasText: "Sales or sign-ups it brought" })).toContainText("not counted");

  // Checking again keeps the same posts.
  await owner.getByRole("button", { name: "Check posts now" }).click();
  await expect(owner.getByText(/^Checked\. /)).toBeVisible();

  // Reuse what worked: one step plans a new post like it and drafts its brief from the old one.
  await first.getByRole("button", { name: "Make a new post like this" }).click();
  const reuse = heroes.first().getByTestId("post-reuse");
  await expect(reuse).toContainText("A new post like this is planned for");
  await expect(heroes.first().getByRole("button", { name: "Make a new post like this" })).toHaveCount(0);
  await reuse.getByRole("link", { name: "Open its brief" }).click();
  await owner.waitForURL(/\/studio\/briefs\//);
  await expect(owner.getByText("Monsoon getaways").first()).toBeVisible();
  await expect(owner.getByText(/A new post like the LinkedIn post that went out on/).first()).toBeVisible();
  await owner.goBack();

  // An ad started from the post: its creative is chosen in the draft form.
  await heroes.first().getByRole("link", { name: "Start an ad from this post" }).click();
  await owner.waitForURL(/\/ads\?from_post=/);
  await expect(owner.getByTestId("from-hero-post")).toBeVisible();
});
