import { describe, expect, it } from "vitest";

import { AD_PLATFORMS, adPlatformForm } from "@/lib/onboarding";

const words = (p: (typeof AD_PLATFORMS)[number]): string =>
  [p.tile, p.tileHint, p.account.label, p.account.hint, p.account.placeholder, p.manager.label, p.manager.hint, p.nameHint, p.currencyHint, p.connects].join(" ");

describe("ad account form per platform", () => {
  it("never mentions the other platform", () => {
    expect(words(adPlatformForm("meta_ads"))).not.toMatch(/google/i);
    expect(words(adPlatformForm("google_ads"))).not.toMatch(/meta|facebook|instagram/i);
  });

  it("asks for each platform's own IDs", () => {
    expect(adPlatformForm("meta_ads").account.label).toBe("Meta ad account ID");
    expect(adPlatformForm("meta_ads").manager.label).toBe("Business portfolio ID (optional)");
    expect(adPlatformForm("google_ads").account.label).toBe("Google Ads customer ID");
    expect(adPlatformForm("google_ads").manager.label).toBe("Manager account ID (optional)");
    expect(adPlatformForm("google_ads").account.placeholder).toMatch(/\d{3}-\d{3}-\d{4}/);
  });

  it("falls back to Meta for an unknown key", () => {
    expect(adPlatformForm("tiktok_ads").key).toBe("meta_ads");
  });
});
