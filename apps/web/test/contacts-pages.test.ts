import { describe, expect, it } from "vitest";

import { CONTACTS_PER_PAGE, pageOf, pageOfList } from "@/lib/contacts";

const rows = (n: number) => Array.from({ length: n }, (_, i) => i);

describe("pages of the contacts list", () => {
  it("reads the page from the address, and anything odd is the first page", () => {
    expect(pageOf(undefined)).toBe(1);
    expect(pageOf("3")).toBe(3);
    expect(pageOf(["2", "9"])).toBe(2);
    expect(pageOf("0")).toBe(1);
    expect(pageOf("-1")).toBe(1);
    expect(pageOf("abc")).toBe(1);
    expect(pageOf("99999")).toBe(1);
    expect(pageOf("9999")).toBe(1000);
  });

  it("says nothing about pages when everyone fits on one", () => {
    expect(pageOfList(rows(4), 1, 4)).toEqual({ shown: rows(4), line: null, newer: null, older: null });
    expect(pageOfList(rows(CONTACTS_PER_PAGE), 1, 100).line).toBeNull();
  });

  it("shows a page of a longer list with its place and its neighbours", () => {
    const first = pageOfList(rows(CONTACTS_PER_PAGE + 1), 1, 4312);
    expect(first.shown).toHaveLength(CONTACTS_PER_PAGE);
    expect(first).toMatchObject({ line: "Contacts 1 to 100 of 4,312, newest first.", newer: null, older: 2 });
    const last = pageOfList(rows(12), 3, null);
    expect(last).toMatchObject({ line: "Contacts 201 to 212, newest first.", newer: 2, older: null });
    expect(pageOfList([], 5, null)).toMatchObject({ line: "No more contacts.", newer: 4, older: null });
  });
});
