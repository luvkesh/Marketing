import { describe, expect, it } from "vitest";

import { highlight } from "@/lib/post-preview";
import { hashtags } from "@/lib/text-length";
import { readDraft } from "@/lib/policies";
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

describe("a rule's amount follows the currency's decimals (D09)", () => {
  const draft = (amount: string, currency: string) =>
    readDraft({ kind: "cost_above", description: "Big spends", effect: "deny", amount, currency }, { taken: [] });
  it("says a currency with no decimals takes a whole number", () => {
    expect(draft("1.5", "JPY")).toEqual({ problem: "Enter the amount as a whole number: JPY has no decimals, for example 5000." });
    expect(draft("abc", "JPY")).toEqual({ problem: "Enter the amount as a whole number, for example 5000." });
    expect("rule" in draft("1500", "JPY")).toBe(true);
  });
  it("gives an example with the currency's own decimals", () => {
    expect(draft("1.2345", "KWD")).toEqual({ problem: "Enter the amount with at most 3 decimals: that is what KWD has, for example 5000.000." });
    expect(draft("abc", "INR")).toEqual({ problem: "Enter the amount as a number, for example 5000 or 5000.50." });
  });
});
