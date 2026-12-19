import { expect, test, type Page } from "@playwright/test";

import { VIDEO_TOUR } from "../lib/site";

const video = (page: Page) => page.getByLabel(new RegExp(`^${VIDEO_TOUR.title}`));
const paused = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).paused);
const seconds = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).currentTime);

/** Every request for one of the tour's video files, so a test can tell when the page asks for it. */
function videoRequests(page: Page): string[] {
  const asked: string[] = [];
  page.on("request", (request) => {
    const file = new URL(request.url()).pathname;
    if (file === VIDEO_TOUR.mp4 || file === VIDEO_TOUR.webm) asked.push(file);
  });
  return asked;
}

test("landing page video: nothing is fetched or played for a visitor who asked for less motion, until they press Play", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const asked = videoRequests(page);
  await page.goto("/");
  await page.waitForLoadState("load");

  // The first picture is an ordinary image, and the words are there for a screen reader.
  await expect(page.getByRole("img", { name: /^Super Grow OS guided setup on a demo business/ })).toBeVisible();
  for (const part of VIDEO_TOUR.parts) {
    await expect(page.getByRole("listitem").filter({ hasText: part.title })).toContainText(part.text);
  }
  await video(page).scrollIntoViewIfNeeded();
  await page.waitForTimeout(600);
  expect(await paused(page)).toBe(true);
  expect(asked).toEqual([]);

  await page.getByRole("button", { name: "Play the video" }).click();
  await expect(page.getByRole("button", { name: "Pause the video" })).toBeVisible();
  await expect.poll(() => seconds(page)).toBeGreaterThan(0);
  expect(asked.length).toBeGreaterThan(0);

  await page.getByRole("button", { name: "Pause the video" }).click();
  await expect(page.getByRole("button", { name: "Play the video" })).toBeVisible();
  expect(await paused(page)).toBe(true);
});

test("landing page video: plays by itself once on screen, stops when scrolled away, and stays paused when the visitor pauses it", async ({
  page,
}) => {
  await page.goto("/");
  await page.waitForLoadState("load");
  await video(page).scrollIntoViewIfNeeded();
  await expect(page.getByRole("button", { name: "Pause the video" })).toBeVisible();
  await expect.poll(() => seconds(page)).toBeGreaterThan(0);

  // Out of sight it stops, and it picks up again when it is back.
  await page.getByRole("heading", { name: "Questions", exact: true }).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(true);
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(false);

  // The visitor's own pause is kept: scrolling away and back does not start it again.
  await page.getByRole("button", { name: "Pause the video" }).click();
  await page.getByRole("heading", { name: "Questions", exact: true }).scrollIntoViewIfNeeded();
  await video(page).scrollIntoViewIfNeeded();
  await page.waitForTimeout(800);
  expect(await paused(page)).toBe(true);
  await expect(page.getByRole("button", { name: "Play the video" })).toBeVisible();
});
