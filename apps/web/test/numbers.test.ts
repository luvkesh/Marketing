import { describe, expect, it } from "vitest";

import { count, countLocale } from "@/lib/numbers";

describe("plain counts", () => {
  it("use India's grouping when no organization's country is kept (tests, client components)", () => {
    expect(countLocale()).toBe("en-IN");
    expect(count(100000)).toBe("1,00,000");
    expect(count(999)).toBe("999");
  });
});
