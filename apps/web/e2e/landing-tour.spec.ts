import { expect, test, type Page } from "@playwright/test";

import { TOUR } from "../lib/site";

// Record what would be played instead of playing sound: the test browser has no speakers.
async function recordSound(page: Page) {
  await page.addInitScript(() => {
    const played: string[] = [];
    Object.assign(window, { __played: played, __last: null });
    HTMLMediaElement.prototype.play = function play(this: HTMLMediaElement) {
      played.push(new URL(this.src).pathname);
      Object.assign(window, { __last: this });
      return Promise.resolve();
    };
    HTMLMediaElement.prototype.pause = () => undefined;
  });
}

const played = (page: Page) => page.evaluate(() => (window as unknown as { __played: string[] }).__played);
const isMuted = (page: Page) =>
  page.evaluate(() => (window as unknown as { __last: HTMLMediaElement }).__last.muted);
const finishPart = (page: Page) =>
  page.evaluate(() => (window as unknown as { __last: HTMLMediaElement }).__last.dispatchEvent(new Event("ended")));
const scrollTo = (page: Page, id: string) =>
  page.evaluate((target) => {
    const el = document.getElementById(target);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - window.innerHeight / 3, behavior: "instant" });
  }, id);
const audio = (i: number) => TOUR[i]?.audio ?? "";

test("landing page audio tour: silent until asked, then plays each part as the visitor scrolls to it", async ({ page }) => {
  await recordSound(page);
  const fetched: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/landing/tour/")) fetched.push(r.url());
  });
  await page.goto("/");
  const player = page.getByRole("region", { name: "Audio tour" });
  await expect(player).toBeHidden();
  expect(await played(page)).toEqual([]);
  expect(fetched).toEqual([]);

  await page.getByRole("button", { name: "Listen to the tour" }).click();
  await expect(player).toContainText(`1 of ${TOUR.length}`);
  await expect.poll(() => played(page)).toEqual([audio(0)]);

  // Captions are off until CC is pressed.
  await expect(player).not.toContainText(TOUR[0]?.say ?? "");
  await page.getByRole("button", { name: "Captions" }).click();
  await expect(player).toContainText(TOUR[0]?.say ?? "");
  await expect(page.getByRole("button", { name: "Captions" })).toHaveAttribute("aria-pressed", "true");

  // The player sits at the bottom right.
  const box = await player.boundingBox();
  const view = page.viewportSize();
  expect(box && view && box.x + box.width).toBeGreaterThan((view?.width ?? 0) - 40);
  expect(box && view && box.x).toBeGreaterThan((view?.width ?? 0) / 2);

  // When a part ends the page stays where it is and the tour waits for the visitor to scroll.
  const y = await page.evaluate(() => window.scrollY);
  await finishPart(page);
  await expect(player).toContainText("Scroll on for the next part");
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => window.scrollY)).toBe(y);
  expect(await played(page)).toEqual([audio(0)]);

  // Each part plays when its own heading scrolls into view, wherever it is in the tour.
  const pain = TOUR.findIndex((s) => s.target === "pain-title");
  const plan = TOUR.findIndex((s) => s.target === "step-setup-title");
  await scrollTo(page, "pain-title");
  await expect(player).toContainText(`${pain + 1} of ${TOUR.length}`);
  await expect.poll(async () => (await played(page)).at(-1)).toBe(audio(pain));
  await expect(player).toContainText(TOUR[pain]?.say ?? "");

  // Mute keeps the tour going without sound.
  // Its button says whose sound it is: the video above has its own "Turn sound on".
  await page.getByRole("button", { name: "Mute the tour", exact: true }).click();
  expect(await isMuted(page)).toBe(true);
  await page.getByRole("button", { name: "Unmute the tour", exact: true }).click();
  expect(await isMuted(page)).toBe(false);

  // While paused, scrolling plays nothing; resuming plays the part now in view.
  await page.getByRole("button", { name: "Pause the tour" }).click();
  const before = (await played(page)).length;
  await scrollTo(page, "step-setup-title");
  await expect(player).toContainText(`${plan + 1} of ${TOUR.length}`);
  await page.waitForTimeout(300);
  expect((await played(page)).length).toBe(before);
  await page.getByRole("button", { name: "Resume the tour" }).click();
  await expect.poll(async () => (await played(page)).at(-1)).toBe(audio(plan));

  await page.keyboard.press("Escape");
  await expect(player).toBeHidden();
});

test("landing page audio tour: shows the words when a recording cannot play", async ({ page }) => {
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = () => Promise.reject(new DOMException("blocked", "NotAllowedError"));
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Listen to the tour" }).click();
  const player = page.getByRole("region", { name: "Audio tour" });
  await expect(player).toContainText(TOUR[0]?.say ?? "");
  await expect(player).toContainText("words are shown");
});
