import { describe, expect, it } from "vitest";

import { filterOf } from "@/lib/contacts";
import { searchText } from "@/lib/search-text";

describe("search words (t6-4)", () => {
  it("drops control characters such as NUL, which the API refuses", () => {
    expect(searchText("\u0000", 200)).toBe("");
    expect(searchText("goa\u0000 trip\t\n", 200)).toBe("goa trip");
    expect(searchText(undefined, 200)).toBe("");
    expect(searchText("x".repeat(300), 200)).toHaveLength(200);
    expect(searchText("Asha  Rao", 200)).toBe("Asha Rao");
  });

  it("keeps a NUL out of the contacts search", () => {
    expect(filterOf({ q: "\u0000" }).q).toBe("");
  });
});
