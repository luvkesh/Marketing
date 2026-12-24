import { describe, expect, it } from "vitest";

import { count, countLocale, countOf } from "@/lib/numbers";

describe("plain counts", () => {
  it("use India's grouping when no organization's country is kept (tests, client components)", () => {
    expect(countLocale()).toBe("en-IN");
    expect(count(100000)).toBe("1,00,000");
    expect(count(999)).toBe("999");
  });
});

describe("counted things", () => {
  it("say one in the singular and the rest in the plural", () => {
    expect(countOf(1, "order")).toBe("1 order");
    expect(countOf(0, "order")).toBe("0 orders");
    expect(countOf(100000, "customer")).toBe("1,00,000 customers");
    expect(countOf(2, "reply", "replies")).toBe("2 replies");
  });
});
