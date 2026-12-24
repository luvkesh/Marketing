import { describe, expect, it } from "vitest";

import { highlight } from "@/lib/post-preview";
import { hashtags } from "@/lib/text-length";
import { shortAddress } from "@/lib/tracked-links";

describe("hashtags in Indic scripts (B03)", () => {
  it("are coloured in full, vowel signs included", () => {
    const parts = highlight("#दिवाली #தீபாவளி #عرض_خاص").filter((p) => p.marked).map((p) => p.text);
    expect(parts).toEqual(["#दिवाली", "#தீபாவளி", "#عرض_خاص"]);
  });
  it("are counted as one tag each, and a # after a vowel sign is not a new tag", () => {
    expect(hashtags("#दिवाली #தீபாவளி")).toBe(2);
    expect(hashtags("#दिवाली#x")).toBe(1);
  });
});

describe("link destinations are shown as written (B08)", () => {
  it("decodes punycode hosts and percent-encoded paths", () => {
    expect(shortAddress(new URL("https://उदाहरण.भारत/दिवाली").toString())).toBe("उदाहरण.भारत/दिवाली");
    expect(shortAddress("https://xn--mnchen-3ya.de/stra%C3%9Fe")).toBe("münchen.de/straße");
    expect(shortAddress("https://xn--wgbh1c.xn--mgbaam7a8h/")).toBe("مصر.امارات");
  });
  it("keeps what cannot be decoded", () => {
    expect(shortAddress("https://yourshop.in/a%E0%A4")).toBe("yourshop.in/a%E0%A4");
    expect(shortAddress("https://yourshop.in/a%2Fb")).toBe("yourshop.in/a%2Fb");
    expect(shortAddress("https://xn--zz.example/")).toContain("example");
  });
});
