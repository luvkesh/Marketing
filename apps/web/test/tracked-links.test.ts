import { describe, expect, it } from "vitest";

import { HI_PAGES } from "@/lib/i18n/nav";
import { NAV } from "@/lib/nav";
import { PRIVATE_PATHS } from "@/lib/site";
import { cleanAddress, linkPageMetadata, notAClick, shareCode, shortAddress } from "@/lib/tracked-links";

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

  it("previews the link page as the business's, never as an advert for the product", () => {
    const links = [{ name: "गोवा हॉलिडे 🏖️ ऑफर", go_url: "https://x/l/A" }, { name: "Kerala", go_url: "https://x/l/B" }];
    const meta = linkPageMetadata({ brand: "Rao Holidays", links });
    expect(meta.title).toEqual({ absolute: "Rao Holidays: links" });
    expect(meta.description).toBe("Rao Holidays: गोवा हॉलिडे 🏖️ ऑफर · Kerala");
    expect(meta.openGraph).toMatchObject({ title: "Rao Holidays: links", images: [] });
    expect(meta.twitter).toMatchObject({ card: "summary", images: [] });
    expect(meta.applicationName).toBeNull();
    // Nothing names the product or points at its home page.
    expect(JSON.stringify(meta)).not.toMatch(/AutoGrow|siteName|"url"/);
    expect(meta.robots).toEqual({ index: false, follow: false });
    expect(linkPageMetadata({ brand: "Rao Holidays", links: [] }).description).toBe("Links from Rao Holidays.");
    expect(linkPageMetadata(null).title).toEqual({ absolute: "Links" });
  });

  it("shows the code of the short address, the one that opens the link", () => {
    expect(shareCode("http://localhost:3000/l/J5UBUCU9")).toBe("J5UBUCU9");
    expect(shareCode("https://marketing.aertrip.com/l/J5UBUCU9/")).toBe("J5UBUCU9");
    expect(shareCode("https://marketing.aertrip.com/pay/go/AaKeyp")).toBeNull();
  });

  it("does not count a HEAD request or a link-preview bot as a click", () => {
    expect(notAClick("HEAD", "curl/8.5")).toBe(true);
    expect(notAClick("GET", "WhatsApp/2.23.20.0 A")).toBe(true);
    expect(notAClick("GET", "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)")).toBe(true);
    expect(notAClick("GET", "TelegramBot (like TwitterBot)")).toBe(true);
    expect(notAClick("GET", "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36")).toBe(false);
    // Instagram's and WhatsApp's in-app browsers are people.
    expect(notAClick("GET", "Mozilla/5.0 (iPhone) AppleWebKit Instagram 360.0")).toBe(false);
  });

  it("does not count crawlers, scripts or a request with no browser user agent (t2-8)", () => {
    expect(notAClick("GET", "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)")).toBe(true);
    expect(notAClick("GET", "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)")).toBe(true);
    expect(notAClick("GET", "python-requests/2.31.0")).toBe(true);
    expect(notAClick("GET", "curl/8.5.0")).toBe(true);
    expect(notAClick("GET", "Wget/1.21")).toBe(true);
    expect(notAClick("GET", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 HeadlessChrome/131.0 Safari/537.36")).toBe(true);
    expect(notAClick("GET", "")).toBe(true);
    expect(notAClick("GET", null)).toBe(true);
    // A phone whose maker's name ends in "bot" is still a person.
    expect(notAClick("GET", "Mozilla/5.0 (Linux; Android 13; Cubot X30) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36")).toBe(false);
  });
});
