import { describe, expect, it } from "vitest";

import { putBack, putBackAll, type Restorable } from "@/lib/form-put-back";

/** A tick box or radio that, like a real one, flips when clicked and tells its listeners. */
function box(name: string, value: string, type: "checkbox" | "radio", checked = false, group?: Restorable[]) {
  const el: Restorable & { clicks: number } = {
    tagName: "INPUT",
    type,
    name,
    value,
    checked,
    clicks: 0,
    click() {
      el.clicks++;
      if (type === "radio") {
        for (const other of group ?? []) if (other.name === name) other.checked = false;
        el.checked = true;
      } else el.checked = !el.checked;
      onClick(el);
    },
  };
  return el;
}
let onClick: (el: Restorable) => void = () => undefined;

describe("putting a form back after Confirm it's you (t3-01, t5-03)", () => {
  it("clicks ticks and radios, so components holding them in state hear it", () => {
    const fields: Restorable[] = [];
    const all = box("brands", "all", "radio", true, fields);
    const some = box("brands", "some", "radio", false, fields);
    fields.push(all, some);
    expect(putBack(fields, [["brands", "some"]])).toBe(true);
    expect(some.clicks).toBe(1);
    expect(all.clicks).toBe(0);
    expect([all.checked, some.checked]).toEqual([false, true]);
    // Nothing more to change the second time.
    expect(putBack(fields, [["brands", "some"]])).toBe(false);
  });

  it("fills in brand tiles that appear only once Only these brands is chosen", async () => {
    // A stand-in for BrandAccess: the tiles are drawn after the radio's click.
    const fields: Restorable[] = [];
    const all = box("brands", "all", "radio", true, fields);
    const some = box("brands", "some", "radio", false, fields);
    fields.push(all, some);
    let pending = false;
    onClick = (el) => {
      if (el === some) pending = true;
    };
    const draw = async () => {
      if (pending) fields.push(box("brand_id", "b1", "checkbox"), box("brand_id", "b2", "checkbox"));
      pending = false;
    };
    await putBackAll(() => [...fields], [["email", "x@example.test"], ["brands", "some"], ["brand_id", "b2"]], draw);
    onClick = () => undefined;
    const ticked = fields.filter((f) => f.name === "brand_id" && f.checked).map((f) => f.value);
    expect(ticked).toEqual(["b2"]);
  });

  it("sets typed text with an input event, and leaves hidden fields and files alone", () => {
    const events: string[] = [];
    const text: Restorable = { tagName: "INPUT", type: "email", name: "email", value: "", dispatchEvent: (e) => (events.push(e.type), true) };
    const select: Restorable = { tagName: "SELECT", name: "role", value: "marketer", dispatchEvent: (e) => (events.push(e.type), true) };
    const hidden: Restorable = { tagName: "INPUT", type: "hidden", name: "renew", value: "1" };
    const off = box("brand_id", "b1", "checkbox", true);
    off.disabled = true;
    putBack([text, select, hidden, off], [["email", "x@example.test"], ["role", "admin"], ["renew", "0"]]);
    expect([text.value, select.value, hidden.value]).toEqual(["x@example.test", "admin", "1"]);
    expect(events).toEqual(["input", "change"]);
    expect(off.checked).toBe(true);
  });
});
