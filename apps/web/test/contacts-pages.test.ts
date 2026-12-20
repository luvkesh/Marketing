import { describe, expect, it } from "vitest";

import { CONTACTS_PER_PAGE, filterOf, pageLine } from "@/lib/contacts";

describe("pages of the contacts list", () => {
  it("reads the page from the address, and anything odd is the first page", () => {
    const page = (p: string | string[] | undefined) => filterOf({ page: p }).page;
    expect(page(undefined)).toBe(1);
    expect(page("3")).toBe(3);
    expect(page(["2", "9"])).toBe(2);
    expect(page("0")).toBe(1);
    expect(page("-1")).toBe(1);
    expect(page("abc")).toBe(1);
    expect(page("99999")).toBe(1);
    expect(page("9999")).toBe(1000);
  });

  it("says nothing about pages when everyone fits on one", () => {
    expect(pageLine(4, 1, 4)).toEqual({ line: "", newer: null, older: null });
    expect(pageLine(CONTACTS_PER_PAGE, 1, CONTACTS_PER_PAGE).line).toBe("");
  });

  it("shows a page of a longer list with its place and its neighbours", () => {
    expect(pageLine(4312, 1, CONTACTS_PER_PAGE)).toEqual({
      line: "Contacts 1 to 100 of 4,312, newest first.",
      newer: null,
      older: 2,
    });
    expect(pageLine(212, 3, 12)).toEqual({ line: "Contacts 201 to 212 of 212, newest first.", newer: 2, older: null });
    // Past the end: the way back is the last page with contacts (page 4 would be empty too).
    expect(pageLine(212, 5, 0)).toEqual({ line: "", newer: 3, older: null });
    expect(pageLine(0, 3, 0)).toEqual({ line: "", newer: 1, older: null });
  });
});
