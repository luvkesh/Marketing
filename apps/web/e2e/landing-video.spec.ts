import { expect, test, type Page } from "@playwright/test";

import { VIDEO_TOUR } from "../lib/site";

const video = (page: Page) => page.getByLabel(new RegExp(`^${VIDEO_TOUR.title}`));
const paused = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).paused);
const seconds = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).currentTime);
const muted = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).muted);
const loops = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).loop);
/** Whether the browser's own player (play and pause, the bar, the time, volume, full screen) is showing. */
const hasControls = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).controls);
/** What the player's own pause, play and volume buttons do to the video, without guessing where each browser draws them. */
const playerPause = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).pause());
const playerPlay = (page: Page) => video(page).evaluate((el) => (el as HTMLVideoElement).play());
const playerMute = (page: Page, muted: boolean) =>
  video(page).evaluate((el, value) => {
    (el as HTMLVideoElement).muted = value;
  }, muted);
const bigPlay = (page: Page) => page.getByRole("button", { name: "Play the video" });
const soundOn = (page: Page) => page.getByRole("button", { name: "Turn sound on" });
const soundOff = (page: Page) => page.getByRole("button", { name: "Turn sound off" });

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
  await expect(page.getByRole("img", { name: /^AutoGrow X guided setup on a demo business/ })).toBeVisible();
  for (const part of VIDEO_TOUR.parts) {
    await expect(page.getByRole("listitem").filter({ hasText: part.say })).toHaveCount(1);
  }
  await video(page).scrollIntoViewIfNeeded();
  await page.waitForTimeout(600);
  expect(await paused(page)).toBe(true);
  expect(asked).toEqual([]);
  // Until it starts there is one Play button on the picture and no second player under it.
  await expect(bigPlay(page)).toBeVisible();
  expect(await hasControls(page)).toBe(false);

  // A visitor who presses Play hears it, once through, and gets the browser's own player.
  await bigPlay(page).click();
  await expect.poll(() => seconds(page)).toBeGreaterThan(0);
  expect(asked.length).toBeGreaterThan(0);
  expect(await muted(page)).toBe(false);
  expect(await loops(page)).toBe(false);
  await expect(soundOff(page)).toHaveAttribute("aria-pressed", "true");
  await expect(bigPlay(page)).toHaveCount(0);
  expect(await hasControls(page)).toBe(true);

  // Paused in the player, it stays paused and keeps its controls: the big button does not come back.
  await playerPause(page);
  expect(await paused(page)).toBe(true);
  await page.waitForTimeout(400);
  await expect(bigPlay(page)).toHaveCount(0);
  expect(await hasControls(page)).toBe(true);
});

test("landing page video: plays by itself once on screen, stops when scrolled away, and stays paused when the visitor pauses it", async ({
  page,
}) => {
  await page.goto("/");
  await page.waitForLoadState("load");
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => seconds(page)).toBeGreaterThan(0);
  // Once it plays, the picture carries the browser's own player and nothing of ours.
  await expect(bigPlay(page)).toHaveCount(0);
  expect(await hasControls(page)).toBe(true);

  // Out of sight it stops, and it picks up again when it is back.
  await page.getByRole("heading", { name: "Questions, answered", exact: true }).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(true);
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(false);

  // The visitor's own pause is kept: scrolling away and back does not start it again.
  await playerPause(page);
  await page.getByRole("heading", { name: "Questions, answered", exact: true }).scrollIntoViewIfNeeded();
  await video(page).scrollIntoViewIfNeeded();
  await page.waitForTimeout(800);
  expect(await paused(page)).toBe(true);

  // Their own play ends that: from then on the page stops and starts it with the scroll again.
  await playerPlay(page);
  await expect.poll(() => paused(page)).toBe(false);
  await page.getByRole("heading", { name: "Questions, answered", exact: true }).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(true);
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(false);
});

test("landing page video: the browser's own player works by pointer and keyboard", async ({ page }) => {
  await page.goto("/");
  await page.waitForLoadState("load");
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => seconds(page)).toBeGreaterThan(0);
  expect(await hasControls(page)).toBe(true);

  // A press on the picture pauses and plays, as in any player.
  await video(page).click();
  await expect.poll(() => paused(page)).toBe(true);
  await video(page).click();
  await expect.poll(() => paused(page)).toBe(false);

  // So does the space bar, and the arrow keys move through it.
  await video(page).focus();
  await page.keyboard.press("Space");
  await expect.poll(() => paused(page)).toBe(true);
  const before = await seconds(page);
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => seconds(page)).toBeGreaterThan(before);
  await page.keyboard.press("Space");
  await expect.poll(() => paused(page)).toBe(false);

  // Moving to any moment keeps it playing from there.
  await video(page).evaluate((el) => {
    (el as HTMLVideoElement).currentTime = 60;
  });
  await expect.poll(() => seconds(page)).toBeGreaterThan(60);
  expect(await paused(page)).toBe(false);

  // Full screen is the video's own, and it goes on playing there.
  await video(page).click();
  await video(page).evaluate((el) => (el as HTMLVideoElement).requestFullscreen());
  await expect.poll(() => video(page).evaluate((el) => document.fullscreenElement === el)).toBe(true);
  await page.evaluate(() => document.exitFullscreen());
  await expect.poll(() => page.evaluate(() => document.fullscreenElement === null)).toBe(true);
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
  await expect.poll(() => paused(page)).toBe(false);
  await page.getByRole("heading", { name: "Questions, answered", exact: true }).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(true);
});

test("landing page video: silent until the visitor turns the sound on, heard once from the start, and quiet again when it ends or is scrolled away", async ({
  page,
}) => {
  await page.goto("/");
  await page.waitForLoadState("load");
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => seconds(page)).toBeGreaterThan(3);
  // The video and the sound switch under it both on screen, as a visitor reaching for the
  // switch has them. (With only the video centred, the switch sat below the window, and the
  // click's own scroll took the video half out of sight, which rightly silences it.)
  await soundOn(page).evaluate((el) => el.scrollIntoView({ block: "end" }));

  // It starts by itself without sound, in a loop.
  expect(await muted(page)).toBe(true);
  expect(await loops(page)).toBe(true);
  await expect(soundOn(page)).toHaveAttribute("aria-pressed", "false");

  // Sound on: from the first word, once through.
  await soundOn(page).click();
  await expect(soundOff(page)).toHaveAttribute("aria-pressed", "true");
  expect(await muted(page)).toBe(false);
  expect(await loops(page)).toBe(false);
  expect(await seconds(page)).toBeLessThan(3);
  await expect.poll(() => paused(page)).toBe(false);

  // The button turns it off again without stopping the picture.
  await soundOff(page).click();
  await expect(soundOn(page)).toBeVisible();
  expect(await muted(page)).toBe(true);
  expect(await paused(page)).toBe(false);

  // Scrolled away with the sound on, it goes quiet, and it does not talk again when it is back.
  await soundOn(page).click();
  await expect(soundOff(page)).toBeVisible();
  await page.getByRole("heading", { name: "Questions, answered", exact: true }).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(true);
  expect(await muted(page)).toBe(true);
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => paused(page)).toBe(false);
  expect(await muted(page)).toBe(true);
  await expect(soundOn(page)).toBeVisible();

  // When the commentary reaches its end, the page goes back to the silent loop.
  await soundOn(page).evaluate((el) => el.scrollIntoView({ block: "end" }));
  await soundOn(page).click();
  await expect(soundOff(page)).toBeVisible();
  await video(page).evaluate((el, end) => {
    (el as HTMLVideoElement).currentTime = end - 0.4;
  }, VIDEO_TOUR.seconds);
  await expect(soundOn(page)).toBeVisible();
  expect(await muted(page)).toBe(true);
  expect(await loops(page)).toBe(true);
  await expect.poll(() => paused(page)).toBe(false);
});

test("landing page video: the player's own volume button and the switch under the video stay in step", async ({
  page,
}) => {
  await page.goto("/");
  await page.waitForLoadState("load");
  await video(page).scrollIntoViewIfNeeded();
  await expect.poll(() => seconds(page)).toBeGreaterThan(3);
  await expect(soundOn(page)).toBeVisible();

  // Unmuted in the player: heard from where it is, once through, and the switch says so.
  await playerMute(page, false);
  await expect(soundOff(page)).toHaveAttribute("aria-pressed", "true");
  expect(await loops(page)).toBe(false);
  expect(await seconds(page)).toBeGreaterThan(3);
  expect(await paused(page)).toBe(false);

  // Muted in the player: the silent loop again.
  await playerMute(page, true);
  await expect(soundOn(page)).toHaveAttribute("aria-pressed", "false");
  expect(await loops(page)).toBe(true);
  expect(await paused(page)).toBe(false);

  // Turning the volume up or down is not turning the sound on.
  await video(page).evaluate((el) => {
    (el as HTMLVideoElement).volume = 0.5;
  });
  await page.waitForTimeout(300);
  await expect(soundOn(page)).toBeVisible();
  expect(await muted(page)).toBe(true);

  // Unmuted in the player and left to its end, it goes back to the silent loop.
  await playerMute(page, false);
  await expect(soundOff(page)).toBeVisible();
  await video(page).evaluate((el, end) => {
    (el as HTMLVideoElement).currentTime = end - 0.4;
  }, VIDEO_TOUR.seconds);
  await expect(soundOn(page)).toBeVisible();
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
  await soundOn(page).click();
  await expect(page.getByRole("button", { name: "Resume the tour" })).toBeVisible();
  expect(await tourPaused()).toBe(true);
  expect(await muted(page)).toBe(false);

  // And when the tour goes on, the video goes quiet.
  await page.getByRole("button", { name: "Resume the tour" }).click();
  await expect(page.getByRole("button", { name: "Pause the tour" })).toBeVisible();
  await expect.poll(() => muted(page)).toBe(true);
  await expect.poll(tourPaused).toBe(false);
  await expect(soundOn(page)).toBeAttached();

  // The player's own volume button is the video's sound too: the tour waits for it as well.
  await expect.poll(() => paused(page)).toBe(false);
  await playerMute(page, false);
  await expect(page.getByRole("button", { name: "Resume the tour" })).toBeVisible();
  expect(await tourPaused()).toBe(true);
  await expect(soundOff(page)).toBeAttached();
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
