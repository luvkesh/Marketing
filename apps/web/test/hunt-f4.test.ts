import { describe, expect, it } from "vitest";

import { monthGrid, period, weekStart } from "@/lib/calendar";
import { weekInfo, weekOrder } from "@/lib/calendar-week";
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

describe("the calendar's week starts on the business's country's first day (D12)", () => {
  it("Sunday in the US, Monday in India and Germany, Saturday in Egypt", () => {
    expect(weekInfo("US").firstDay).toBe(0);
    expect(weekInfo("JP").firstDay).toBe(0);
    expect(weekInfo("IN")).toEqual({ firstDay: 1, weekend: [6, 0] });
    expect(weekInfo("DE").firstDay).toBe(1);
    expect(weekInfo("EG").firstDay).toBe(6);
    expect(weekInfo(null).firstDay).toBe(1);
    expect(weekInfo("not a country").firstDay).toBe(1);
    expect(weekOrder(0)).toEqual([0, 1, 2, 3, 4, 5, 6]);
    expect(weekOrder(6)).toEqual([6, 0, 1, 2, 3, 4, 5]);
  });
  it("weeks and month grids start on that day", () => {
    // 2027-01-10 is a Sunday.
    expect(weekStart("2027-01-10")).toBe("2027-01-04");
    expect(weekStart("2027-01-10", 0)).toBe("2027-01-10");
    expect(weekStart("2027-01-09", 0)).toBe("2027-01-03");
    expect(period("week", "2027-01-12", 0)).toMatchObject({ start: "2027-01-10", end: "2027-01-16" });
    const grid = monthGrid("2027-02-10", 0);
    expect(grid[0]![0]).toBe("2027-01-31");
    expect(grid.at(-1)!.at(-1)).toBe("2027-03-06");
  });
});
