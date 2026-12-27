import { describe, expect, it } from "vitest";

import manifest from "@/app/manifest";
import { THEME_COLOR, themeColors } from "@/lib/preferences";

describe("installed app manifest (t1-16)", () => {
  it("starts in the same colour the page's light theme-color gives", () => {
    const m = manifest();
    expect(m.theme_color).toBe(THEME_COLOR.light);
    expect(m.background_color).toBe(THEME_COLOR.light);
    expect(themeColors("auto")[0]?.color).toBe(m.theme_color);
  });
});
