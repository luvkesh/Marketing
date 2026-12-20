import { expect, test, type Page } from "@playwright/test";

import { VIDEO_TOUR } from "../lib/site";

const video = (page: Page) => page.getByLabel(new RegExp(`^${VIDEO_TOUR.title}`));
const paused = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).paused);
const seconds = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).currentTime);
const muted = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).muted);
const loops = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).loop);

/** Every request for one of the tour's video files, so a test can tell when the page asks for it. */
function videoRequests(page: Page): string[] {
  const asked: string[] = [];
  page.on("request", (request) => {
    const file = new URL(request.url()).pathname;
    if (file === VIDEO_TOUR.mp4 || file === VIDEO_TOUR.small || file === VIDEO_TOUR.webm) asked.push(file);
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
    await expect(page.getByRole("listitem").filter({ hasText: part.say })).toHaveCount(1);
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

test("landing page video: goes by where it is now when a busy browser reports two moves at once", async ({ page }) => {
  // A slow device hands the page an old sighting and the newest one together. Here every report
  // about the video is given a made-up older one in front of it that says the opposite.
  await page.addInitScript(() => {
    const Real = window.IntersectionObserver;
    window.IntersectionObserver = class extends Real {
      constructor(callback: IntersectionObserverCallback, options?: IntersectionObserverInit) {
        super((entries, observer) => {
          const older = entries
            .filter((entry) => entry.target instanceof HTMLVideoElement)
            .map(
              (entry) =>
                ({
                  target: entry.target,
                  time: entry.time - 1,
                  isIntersecting: !entry.isIntersecting,
                  intersectionRatio: entry.isIntersecting ? 0 : 1,
                  boundingClientRect: entry.boundingClientRect,
                  intersectionRect: entry.intersectionRect,
                  rootBounds: entry.rootBounds,
                }) as IntersectionObserverEntry,
            );
          callback([...older, ...entries], observer);
        }, options);
      }
    };
  });
  await page.goto("/");
  await page.waitForLoadState("load");
  await video(page).scrollIntoViewIfNeeded();
  await expect(page.getByRole("button", { name: "Pause the video" })).toBeVisible();
  await page.getByRole("heading", { name: "Questions", exact: true }).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(true);
});

test("landing page video: silent until the visitor turns the sound on, heard once from the start, and quiet again when it ends or is scrolled away", async ({
  page,
}) => {
  await page.goto("/");
  await page.waitForLoadState("load");
  await video(page).scrollIntoViewIfNeeded();
  await expect(page.getByRole("button", { name: "Pause the video" })).toBeVisible();
  await expect.poll(() => seconds(page)).toBeGreaterThan(3);

  // It starts by itself without sound, in a loop.
  expect(await muted(page)).toBe(true);
  expect(await loops(page)).toBe(true);
  const soundOn = page.getByRole("button", { name: "Turn sound on" });
  await expect(soundOn).toHaveAttribute("aria-pressed", "false");

  // Sound on: from the first word, once through.
  await soundOn.click();
  const soundOff = page.getByRole("button", { name: "Turn sound off" });
  await expect(soundOff).toHaveAttribute("aria-pressed", "true");
  expect(await muted(page)).toBe(false);
  expect(await loops(page)).toBe(false);
  expect(await seconds(page)).toBeLessThan(3);
  await expect.poll(() => paused(page)).toBe(false);

  // The button turns it off again without stopping the picture.
  await soundOff.click();
  await expect(soundOn).toBeVisible();
  expect(await muted(page)).toBe(true);
  expect(await paused(page)).toBe(false);

  // Scrolled away with the sound on, it goes quiet, and it does not talk again when it is back.
  await soundOn.click();
  await expect(soundOff).toBeVisible();
  await page.getByRole("heading", { name: "Questions", exact: true }).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(true);
  expect(await muted(page)).toBe(true);
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(false);
  expect(await muted(page)).toBe(true);
  await expect(soundOn).toBeVisible();

  // When the commentary reaches its end, the page goes back to the silent loop.
  await soundOn.click();
  await expect(soundOff).toBeVisible();
  await video(page).evaluate((el, end) => {
    (el as HTMLVideoElement).currentTime = end - 0.4;
  }, VIDEO_TOUR.seconds);
  await expect(soundOn).toBeVisible();
  expect(await muted(page)).toBe(true);
  expect(await loops(page)).toBe(true);
  await expect.poll(() => paused(page)).toBe(false);
});

test("landing page video: the commentary and the audio tour never talk over each other", async ({ page }) => {
  // Keep hold of the tour's sound player, which is not on the page, to see whether it is playing.
  await page.addInitScript(() => {
    const made: HTMLAudioElement[] = [];
    const Real = window.Audio;
    Object.assign(window, {
      __tourAudio: made,
      Audio: function Audio() {
        const el = new Real();
        made.push(el);
        return el;
      },
    });
  });
  const tourPaused = () =>
    page.evaluate(() => (window as unknown as { __tourAudio: HTMLAudioElement[] }).__tourAudio[0]?.paused);
  await page.goto("/");
  await page.waitForLoadState("load");

  // The tour is talking; turning the video's sound on makes the tour wait.
  await page.getByRole("button", { name: "Listen to the tour" }).click();
  await expect(page.getByRole("button", { name: "Pause the tour" })).toBeVisible();
  await expect.poll(tourPaused).toBe(false);
  await page.getByRole("button", { name: "Turn sound on" }).click();
  await expect(page.getByRole("button", { name: "Resume the tour" })).toBeVisible();
  expect(await tourPaused()).toBe(true);
  expect(await muted(page)).toBe(false);

  // And when the tour goes on, the video goes quiet.
  await page.getByRole("button", { name: "Resume the tour" }).click();
  await expect(page.getByRole("button", { name: "Pause the tour" })).toBeVisible();
  await expect.poll(() => muted(page)).toBe(true);
  await expect.poll(tourPaused).toBe(false);
  await expect(page.getByRole("button", { name: "Turn sound on" })).toBeAttached();
});

test("landing page video: a wide screen gets the sharp file and a phone the lighter one", async ({ page }) => {
  for (const [width, height, file] of [
    [1280, 720, VIDEO_TOUR.mp4],
    [390, 844, VIDEO_TOUR.small],
  ] as const) {
    await page.setViewportSize({ width, height });
    const asked = videoRequests(page);
    await page.goto("/");
    await page.waitForLoadState("load");
    await video(page).scrollIntoViewIfNeeded();
    await expect.poll(() => asked[0]).toBe(file);
    await expect.poll(() => paused(page)).toBe(false);
    expect([...new Set(asked)]).toEqual([file]);
    // The picture really is the size the page says, or the same shape on a phone.
    const shown = await video(page).evaluate((el) => {
      const v = el as HTMLVideoElement;
      return { width: v.videoWidth, height: v.videoHeight };
    });
    expect(shown.width * VIDEO_TOUR.height).toBe(shown.height * VIDEO_TOUR.width);
    expect(shown.width).toBe(file === VIDEO_TOUR.mp4 ? VIDEO_TOUR.width : 1280);
  }
});
