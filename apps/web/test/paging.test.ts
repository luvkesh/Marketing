import { describe, expect, it } from "vitest";

import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";

describe("numbered pages for long lists", () => {
  it("reads the page from the address, anything odd being the first", () => {
    expect(pageNumber(undefined)).toBe(1);
    expect(pageNumber("3")).toBe(3);
    expect(pageNumber(["4", "5"])).toBe(4);
    expect(pageNumber("0")).toBe(1);
    expect(pageNumber("-2")).toBe(1);
    expect(pageNumber("2x")).toBe(1);
    expect(pageNumber("123456")).toBe(1);
    expect(offsetOf(1, 50)).toBe(0);
    expect(offsetOf(3, 50)).toBe(100);
  });

  it("says which rows a page shows of how many, with the pages either side", () => {
    expect(pageOf(2000, 1, 50, 50, "Products")).toEqual({
      page: 1,
      line: "Products 1 to 50 of 2,000.",
      previous: null,
      next: 2,
    });
    expect(pageOf(2000, 2, 50, 50, "Products")).toMatchObject({ line: "Products 51 to 100 of 2,000.", previous: 1, next: 3 });
    expect(pageOf(120, 3, 50, 20, "Products")).toMatchObject({ line: "Products 101 to 120 of 120.", previous: 2, next: null });
  });

  it("says nothing when everything fits on one page", () => {
    expect(pageOf(30, 1, 50, 30, "Products")).toEqual({ page: 1, line: "", previous: null, next: null });
  });

  it("links a page past the end back to the last page", () => {
    expect(pageOf(120, 9, 50, 0, "Products")).toEqual({ page: 9, line: "", previous: 3, next: null });
    expect(pageOf(0, 1, 50, 0, "Products")).toEqual({ page: 1, line: "", previous: null, next: null });
  });

  it("links a full page to the next when the list has no total", () => {
    expect(pageOf(null, 1, 50, 50, "Comments")).toEqual({ page: 1, line: "Comments 1 to 50.", previous: null, next: 2 });
    expect(pageOf(null, 2, 50, 7, "Comments")).toEqual({ page: 2, line: "Comments 51 to 57.", previous: 1, next: null });
    expect(pageOf(null, 1, 50, 7, "Comments")).toEqual({ page: 1, line: "", previous: null, next: null });
    expect(pageOf(null, 3, 50, 0, "Comments")).toEqual({ page: 3, line: "", previous: 2, next: null });
  });

  it("keeps the filters in the page's address and leaves out empty ones", () => {
    expect(pageHref("/o/a/b/c/catalog", { q: "goa", edit: undefined }, 2)).toBe("/o/a/b/c/catalog?q=goa&page=2");
    expect(pageHref("/o/a/b/c/catalog", { q: "" }, 1)).toBe("/o/a/b/c/catalog");
  });
});
