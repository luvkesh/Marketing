import { expect, test } from "@playwright/test";

import { TOUR } from "../lib/site";

test("landing page audio tour: silent until asked, then reads each part and can be paused, skipped and closed", async ({
  page,
}) => {
  // Record what would be spoken instead of playing sound: headless browsers have no voices.
  await page.addInitScript(() => {
    const spoken: string[] = [];
    Object.assign(window, { __spoken: spoken, __last: null });
    Object.defineProperty(window, "speechSynthesis", {
      value: {
        speak: (u: { text: string }) => {
          spoken.push(u.text);
          Object.assign(window, { __last: u });
        },
        cancel: () => undefined,
        getVoices: () => [],
      },
    });
    Object.assign(window, {
      SpeechSynthesisUtterance: class {
        lang = "";
        voice: unknown = null;
        onend: (() => void) | null = null;
        constructor(public text: string) {}
      },
    });
  });
  const spoken = () => page.evaluate(() => (window as unknown as { __spoken: string[] }).__spoken);
  const finishSpeaking = () => page.evaluate(() => (window as unknown as { __last: { onend: () => void } }).__last.onend());
  const say = (i: number) => TOUR[i]?.say ?? "";

  await page.goto("/");
  const player = page.getByRole("region", { name: "Audio tour" });
  await expect(player).toBeHidden();
  expect(await spoken()).toEqual([]);

  await page.getByRole("button", { name: "Listen to the tour" }).click();
  await expect(player).toContainText(say(0));
  await expect(player).toContainText(`1 of ${TOUR.length}`);
  await expect.poll(spoken).toEqual([say(0)]);

  // When one part has been read, the next starts by itself and its part of the page is shown.
  await finishSpeaking();
  await expect(player).toContainText(say(1));
  await expect.poll(async () => (await spoken()).at(-1)).toBe(say(1));

  await page.getByRole("button", { name: "Next part" }).click();
  await expect(player).toContainText(say(2));
  await expect(page.getByRole("heading", { name: "It plans your month." })).toBeInViewport();

  // Pausing stops the reading; resuming reads the same part again from its start.
  await page.getByRole("button", { name: "Pause the tour" }).click();
  const before = (await spoken()).length;
  await page.getByRole("button", { name: "Resume the tour" }).click();
  await expect.poll(async () => (await spoken()).length).toBe(before + 1);
  expect((await spoken()).at(-1)).toBe(say(2));

  await page.getByRole("button", { name: "Previous part" }).click();
  await expect(player).toContainText(say(1));

  await page.keyboard.press("Escape");
  await expect(player).toBeHidden();
});
