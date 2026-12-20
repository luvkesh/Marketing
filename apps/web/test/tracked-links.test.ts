import { describe, expect, it } from "vitest";

import { HI_PAGES } from "@/lib/i18n/nav";
import { NAV } from "@/lib/nav";
import { PRIVATE_PATHS } from "@/lib/site";
import { cleanAddress, shortAddress } from "@/lib/tracked-links";

describe("tracked links", () => {
  it("is in Reach customers, with a Hindi label", () => {
    expect(NAV.find((n) => n.segment === "tracked-links")?.group).toBe("reach");
    expect(HI_PAGES["tracked-links"]).toBeTruthy();
  });

  it("keeps short addresses out of search engines", () => {
    expect(PRIVATE_PATHS).toContain("/l/");
  });

  it("accepts an address typed without https and keeps its own values", () => {
    expect(cleanAddress("yourshop.in/offers?room=2")).toBe("https://yourshop.in/offers?room=2");
    expect(cleanAddress(" https://yourshop.in ")).toBe("https://yourshop.in/");
  });

  it("refuses anything that is not a public HTTPS page", () => {
    for (const bad of [
      "",
      "http://yourshop.in",
      "javascript:alert(1)",
      "https://user:secret@yourshop.in",
      "https://localhost/offers",
      "https://yourshop.in:8443/",
      "your shop.in",
      "mailto:someone@yourshop.in",
    ]) {
      expect(cleanAddress(bad), bad).toBeNull();
    }
  });

  it("shows an address without the scheme and the query", () => {
    expect(shortAddress("https://yourshop.in/offers?utm_source=x")).toBe("yourshop.in/offers");
    expect(shortAddress("https://yourshop.in/")).toBe("yourshop.in");
    expect(shortAddress("not an address")).toBe("not an address");
  });
});
