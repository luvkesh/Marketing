import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const SRC = readFileSync(join(__dirname, "..", "components", "landing-video.tsx"), "utf8");

describe("landing page video, scrolled away", () => {
  it("keeps playing in iPhone Safari's own full screen, as in the standard one and picture-in-picture", () => {
    expect(SRC).toContain("webkitDisplayingFullscreen === true");
    expect(SRC).toMatch(/document\.fullscreenElement === el \|\| iphoneFull\) return;/);
  });
});
