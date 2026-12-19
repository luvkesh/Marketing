import { expect, test } from "@playwright/test";

import { TOUR } from "../lib/site";

test("landing page audio tour: silent until asked, then plays each part's recording and can be paused, skipped and closed", async ({
  page,
}) => {
  // Record what would be played instead of playing sound: the test browser has no speakers.
  await page.addInitScript(() => {
    const played: string[] = [];
    const pauses: string[] = [];
    Object.assign(window, { __played: played, __pauses: pauses, __last: null });
    HTMLMediaElement.prototype.play = function play(this: HTMLMediaElement) {
      played.push(new URL(this.src).pathname);
      Object.assign(window, { __last: this });
      return Promise.resolve();
    };
    HTMLMediaElement.prototype.pause = function pause(this: HTMLMediaElement) {
      pauses.push(this.src ? new URL(this.src).pathname : "");
    };
  });
  const played = () => page.evaluate(() => (window as unknown as { __played: string[] }).__played);
  const pauses = () => page.evaluate(() => (window as unknown as { __pauses: string[] }).__pauses);
  const finishPart = () =>
    page.evaluate(() => (window as unknown as { __last: HTMLMediaElement }).__last.dispatchEvent(new Event("ended")));
  const say = (i: number) => TOUR[i]?.say ?? "";
  const audio = (i: number) => TOUR[i]?.audio ?? "";

  // No recording is fetched before the visitor asks for the tour.
  const fetched: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/landing/tour/")) fetched.push(r.url());
  });
  await page.goto("/");
  const player = page.getByRole("region", { name: "Audio tour" });
  await expect(player).toBeHidden();
  expect(await played()).toEqual([]);
  expect(fetched).toEqual([]);

  await page.getByRole("button", { name: "Listen to the tour" }).click();
  await expect(player).toContainText(say(0));
  await expect(player).toContainText(`1 of ${TOUR.length}`);
  await expect.poll(played).toEqual([audio(0)]);

  // When one part has played, the next starts by itself and its part of the page is shown.
  await finishPart();
  await expect(player).toContainText(say(1));
  await expect.poll(played).toEqual([audio(0), audio(1)]);

  await page.getByRole("button", { name: "Next part" }).click();
  await expect(player).toContainText(say(2));
  await expect(page.getByRole("heading", { name: "It plans your month." })).toBeInViewport();
  await expect.poll(async () => (await played()).at(-1)).toBe(audio(2));

  // Pausing stops the sound; resuming carries on with the same part.
  await page.getByRole("button", { name: "Pause the tour" }).click();
  await expect.poll(async () => (await pauses()).at(-1)).toBe(audio(2));
  const before = (await played()).length;
  await page.getByRole("button", { name: "Resume the tour" }).click();
  await expect.poll(async () => (await played()).length).toBe(before + 1);
  expect((await played()).at(-1)).toBe(audio(2));

  await page.getByRole("button", { name: "Previous part" }).click();
  await expect(player).toContainText(say(1));
  await expect.poll(async () => (await played()).at(-1)).toBe(audio(1));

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
  await expect(player).toContainText("shown as text");
  await page.getByRole("button", { name: "Next part" }).click();
  await expect(player).toContainText(TOUR[1]?.say ?? "");
});
