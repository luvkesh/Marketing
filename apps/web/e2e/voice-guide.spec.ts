import { expect, test } from "@playwright/test";

import { guideAudio } from "../lib/voice-guide";
import { onboard, openPage } from "./helpers";

test("voice guide: switched on in the top bar, it plays each page's guide and stays on", async ({ browser }) => {
  const page = await onboard(browser, `voice-${Date.now()}@example.test`, "Voice Co", "Main");
  // Record what would be played instead of playing sound: the test browser has no speakers.
  await page.addInitScript(() => {
    const played: string[] = [];
    Object.assign(window, { __played: played });
    HTMLMediaElement.prototype.play = function play(this: HTMLMediaElement) {
      played.push(new URL(this.src).pathname);
      return Promise.resolve();
    };
    HTMLMediaElement.prototype.pause = () => undefined;
  });
  await page.reload();
  const spoken = () => page.evaluate(() => (window as unknown as { __played: string[] }).__played);

  const toggle = page.getByRole("button", { name: "Voice guide", exact: true });
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await expect.poll(spoken).toEqual([guideAudio("home")]);

  await page.getByRole("button", { name: "Hear this page's guide again" }).click();
  await expect.poll(spoken).toEqual([guideAudio("home"), guideAudio("home")]);

  // Moving to another page reads that page's guide; the choice is kept across a reload.
  await openPage(page, "Goals");
  await page.waitForURL("**/objectives");
  await expect.poll(async () => (await spoken()).at(-1)).toBe(guideAudio("objectives"));
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");

  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByRole("button", { name: "Hear this page's guide again" })).toBeHidden();
});
