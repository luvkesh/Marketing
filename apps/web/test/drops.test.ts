import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { ART } from "@/lib/art";
import { FIX_ART, channelLabel, channelLogoKey, dropHref, fixBrand, fixHref } from "@/lib/drops";

// The API's playbook of fixes (mos.reports.dips.PLAYBOOK): every fix it can suggest has an icon.
const playbook = readFileSync(fileURLToPath(new URL("../../api/src/mos/reports/dips.py", import.meta.url)), "utf8");
const keys = [...playbook.matchAll(/Fix\(\s*"([a-z_]+)"/g)].map((m) => m[1]!);
const pages = [...playbook.matchAll(/Fix\(\s*"[a-z_]+",[\s\S]*?"([a-z/-]+)",\s*\)/g)].map((m) => m[1]!);

describe("drops and fixes", () => {
  it("gives every fix in the API's playbook a 3D icon from the set", () => {
    expect(keys.length).toBeGreaterThan(10);
    for (const key of keys) {
      expect(FIX_ART[key], key).toBeDefined();
      expect(ART).toContain(FIX_ART[key]);
    }
  });

  it("sends every fix to a brand page that exists", () => {
    expect(pages).toHaveLength(keys.length);
    for (const page of pages) {
      const file = fileURLToPath(new URL(`../app/o/[org]/b/[brand]/${page}/page.tsx`, import.meta.url));
      expect(existsSync(file), page).toBe(true);
    }
  });

  it("keeps the period, sample numbers and channel in the fix screen's address", () => {
    expect(dropHref("o1", "b1", "impressions", { days: 30, demo: false })).toBe(
      "/o/o1/b/b1/analytics/drops/impressions?days=30",
    );
    expect(dropHref("o1", "b1", "sessions", { days: 7, demo: true, channel: "website" })).toBe(
      "/o/o1/b/b1/analytics/drops/sessions?days=7&sample=1&channel=website",
    );
    expect(fixHref("o1", "b1", "calendar/month-plan")).toBe("/o/o1/b/b1/calendar/month-plan");
  });

  it("names channels in plain words", () => {
    expect(channelLabel("organic_search")).toBe("Google Search");
    expect(channelLabel("instagram")).toBe("Instagram");
    expect(channelLabel("new_place")).toBe("New place");
  });

  it("names the official logo of each channel and of the WhatsApp fix", () => {
    expect(channelLogoKey("meta_ads")).toBe("meta");
    expect(channelLogoKey("organic_search")).toBe("google");
    expect(channelLogoKey("google_ads")).toBe("google_ads");
    expect(channelLogoKey("website")).toBe("website");
    expect(fixBrand("whatsapp")).toBe("whatsapp");
    expect(fixBrand("email")).toBeNull();
  });
});
