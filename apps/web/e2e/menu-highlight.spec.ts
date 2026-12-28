import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** How far the current page's highlight is from its menu item, in pixels. */
const offset = (): number => {
  const item = document.querySelector('nav[aria-label="Modules"] a[aria-current="page"]');
  const pill = item?.querySelector("span[aria-hidden]");
  return item && pill ? Math.abs(pill.getBoundingClientRect().top - item.getBoundingClientRect().top) : 999;
};

test("menu: the highlight sits on the current page from the moment it shows, after scrolling", async ({ browser }) => {
  const page = await onboard(browser, `menu-${Date.now()}@example.test`, "Menu Co", "Main");
  // A short window, so the menu and the page both scroll.
  await page.setViewportSize({ width: 1280, height: 600 });
  for (const label of ["Email", "Lead Hunter", "Studio"]) {
    await page.mouse.wheel(0, 800);
    await page.evaluate(() => document.querySelector('aside[aria-label="Menu"] [data-slot="menu-scroll"]')?.scrollTo(0, 400));
    await openPage(page, label);
    // Sampled while it appears: it used to fly in from the last page's spot for about 300 ms.
    for (let i = 0; i < 8; i++) {
      expect(await page.evaluate(offset)).toBeLessThanOrEqual(1);
      await page.waitForTimeout(40);
    }
  }
});
