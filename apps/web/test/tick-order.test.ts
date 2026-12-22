import { describe, expect, it } from "vitest";

import { inTickOrder, tickOrder } from "@/lib/tick-order";

describe("pictures ticked for a post keep the order they were ticked in", () => {
  it("adds a new tick at the end and drops what was unticked", () => {
    // Page order is a, b, c, d. Ticked c, then a, then d.
    let order = tickOrder([], ["c"]);
    order = tickOrder(order, ["a", "c"]);
    order = tickOrder(order, ["a", "c", "d"]);
    expect(order).toEqual(["c", "a", "d"]);
    // Unticking a keeps the rest in their order; ticking it again puts it last.
    order = tickOrder(order, ["c", "d"]);
    expect(order).toEqual(["c", "d"]);
    expect(tickOrder(order, ["a", "c", "d"])).toEqual(["c", "d", "a"]);
    expect(tickOrder(order, [])).toEqual([]);
  });

  it("sends a form's pictures in tick order and leaves its other fields alone", () => {
    const data = new FormData();
    for (const id of ["a", "c", "d"]) data.append("asset_version_ids", id);
    data.append("note", "hello");
    inTickOrder(data, "asset_version_ids", ["c", "a", "d"]);
    expect(data.getAll("asset_version_ids")).toEqual(["c", "a", "d"]);
    expect(data.get("note")).toBe("hello");
  });

  it("never sends a picture the form did not, and keeps one ticked before the page was ready", () => {
    const data = new FormData();
    for (const id of ["a", "b", "d"]) data.append("asset_version_ids", id);
    // "c" was unticked without the page noticing; "b" was ticked before it was ready.
    inTickOrder(data, "asset_version_ids", ["d", "c", "a"]);
    expect(data.getAll("asset_version_ids")).toEqual(["d", "a", "b"]);
    const none = new FormData();
    inTickOrder(none, "asset_version_ids", ["a"]);
    expect(none.getAll("asset_version_ids")).toEqual([]);
  });
});
