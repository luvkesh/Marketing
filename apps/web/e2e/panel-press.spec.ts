import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/**
 * A press inside a panel that is still opening (Disclosure in packages/ui). The browser brings a
 * button into view before it is pressed. While the panel was `overflow: hidden` that scrolled the
 * part-open panel itself, its content slid back as the panel grew, and the press landed beside
 * the button: nothing happened, and no message said so. On busy CI runners that lost "Preview
 * ranking", "Start brief", "Reject plan" and a version link, a different one each time.
 */
test("panel: a button in a panel that is still opening is not slid away from under a press", async ({ browser }) => {
  const page = await onboard(browser, `panel-${Date.now()}@example.test`, "Panel Co", "Main");
  await openPage(page, "Ideas");
  const weights = page.getByRole("region", { name: "What counts in the score" });
  await weights.getByRole("button", { name: "Change the weights" }).click();
  const preview = weights.getByRole("button", { name: "Preview ranking" });

  // Hold the panel half open, and bring its last button into view.
  const half = await preview.evaluate((button) => {
    const panel = button.closest<HTMLElement>('[data-slot="disclosure"] > div')!;
    // Opened again from the start, so the test does not depend on how fast it got here.
    panel.style.animationName = "none";
    void panel.offsetHeight;
    panel.style.animationName = "";
    const [opening] = panel.getAnimations();
    if (!opening) throw new Error("the panel has no opening animation");
    opening.pause();
    opening.currentTime = Number(opening.effect!.getComputedTiming().duration) / 4;
    button.scrollIntoView({ block: "center", behavior: "instant" });
    const seen = { partOpen: panel.clientHeight < panel.scrollHeight, slid: panel.scrollTop };
    opening.play();
    return seen;
  });
  expect(half).toEqual({ partOpen: true, slid: 0 });

  await preview.click();
  await expect(weights.getByRole("region", { name: "Preview" }).getByText("Nothing open to rank.")).toBeVisible();
});
