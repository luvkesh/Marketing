import { describe, expect, it } from "vitest";

import { CHANNEL_BRANDS, channelBrand } from "@/lib/channel-brands";

describe("official channel logos", () => {
  it("finds a brand by the app's key or by its name", () => {
    expect(channelBrand("instagram")?.name).toBe("Instagram");
    expect(channelBrand("WhatsApp")?.color).toBe("#25D366");
    expect(channelBrand("Google Ads")?.key).toBe("google_ads");
    expect(channelBrand("Website")).toBeNull();
    expect(channelBrand("Email")).toBeNull();
  });

  it("holds one drawable shape and one colour for each", () => {
    for (const brand of Object.values(CHANNEL_BRANDS)) {
      expect(brand.color).toMatch(/^#[0-9A-F]{6}$/);
      expect(brand.path).toMatch(/^M[\d.\- ,a-zA-Z]+$/);
    }
  });
});
