import { expect, test } from "@playwright/test";

import { VOICE_GUIDE } from "../lib/voice-guide";
import { onboard, openPage } from "./helpers";

test("voice guide: switched on in the top bar, it reads each page's guide and stays on", async ({ browser }) => {
  const page = await onboard(browser, `voice-${Date.now()}@example.test`, "Voice Co", "Main");
  // Record what would be spoken instead of playing sound: headless browsers have no voices.
  await page.addInitScript(() => {
    const spoken: string[] = [];
    Object.assign(window, { __spoken: spoken });
    Object.defineProperty(window, "speechSynthesis", {
      value: {
        speak: (u: { text: string }) => spoken.push(u.text),
        cancel: () => undefined,
        getVoices: () => [],
      },
    });
    Object.assign(window, {
      SpeechSynthesisUtterance: class {
        lang = "";
        voice: unknown = null;
        constructor(public text: string) {}
      },
    });
  });
  await page.reload();
  const spoken = () => page.evaluate(() => (window as unknown as { __spoken: string[] }).__spoken);

  const toggle = page.getByRole("button", { name: "Voice guide", exact: true });
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await expect.poll(spoken).toEqual([VOICE_GUIDE.home]);

  await page.getByRole("button", { name: "Hear this page's guide again" }).click();
  await expect.poll(spoken).toEqual([VOICE_GUIDE.home, VOICE_GUIDE.home]);

  // Moving to another page reads that page's guide; the choice is kept across a reload.
  await openPage(page, "Goals");
  await page.waitForURL("**/objectives");
  await expect.poll(async () => (await spoken()).at(-1)).toBe(VOICE_GUIDE.objectives);
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");

  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByRole("button", { name: "Hear this page's guide again" })).toBeHidden();
});
