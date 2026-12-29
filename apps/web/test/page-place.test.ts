import { formatPlace, parsePlace, placeSlug, readPlace, togglePlaceItem, writePlace } from "@mos/ui";
import { afterEach, describe, expect, it } from "vitest";

import { keepable, putChoiceBack, soleGroup, type ChoiceField } from "@/lib/page-place";
import { markHashed } from "@/lib/hash-highlight";

describe("the place in the address (#key=value)", () => {
  it("reads a plain anchor and key=value pairs", () => {
    const place = parsePlace("#entry-42&tab=runs&open=more-options,edit-2");
    expect(place.anchor).toBe("entry-42");
    expect(place.values.get("tab")).toBe("runs");
    expect(place.values.get("open")).toBe("more-options,edit-2");
  });

  it("writes it back readable, the anchor first", () => {
    const values = new Map([
      ["tab", "runs"],
      ["open", "more-options,edit-2"],
    ]);
    expect(formatPlace({ anchor: "entry-42", values })).toBe("#entry-42&tab=runs&open=more-options,edit-2");
    expect(formatPlace({ anchor: "", values: new Map() })).toBe("");
    expect(formatPlace({ anchor: "", values: new Map([["q", "a&b=c"]]) })).toBe("#q=a%26b%3Dc");
    expect(parsePlace("#q=a%26b%3Dc").values.get("q")).toBe("a&b=c");
  });

  it("survives a malformed escape", () => {
    expect(parsePlace("#%E0%A4&tab=x").anchor).toBe("%E0%A4");
    expect(parsePlace("#%E0%A4&tab=x").values.get("tab")).toBe("x");
  });

  it("makes short names from labels, in any script", () => {
    expect(placeSlug("More options…")).toBe("more-options");
    expect(placeSlug("Reject…")).toBe("reject");
    expect(placeSlug("और विकल्प")).toBe("और-विकल्प");
    expect(placeSlug("…")).toBe("panel");
  });

  it("highlights only the anchor of a place", () => {
    const set: string[] = [];
    const doc = {
      getElementById: (id: string) => (id === "comment-a" ? { setAttribute: () => set.push(id) } : null),
      querySelectorAll: () => [],
    };
    expect(markHashed(doc, "#comment-a&open=reply")).toBe(true);
    expect(set).toEqual(["comment-a"]);
    expect(markHashed(doc, "#open=reply")).toBe(false);
  });
});

describe("writing the place", () => {
  const g = globalThis as unknown as { window?: unknown };
  afterEach(() => {
    delete g.window;
  });
  function fakeWindow(hash = "") {
    const replaced: string[] = [];
    const events: string[] = [];
    const w = {
      location: { pathname: "/o/1/b/2/contacts", search: "?page=2", hash },
      history: {
        replaceState: (_s: unknown, _t: string, url: string) => {
          replaced.push(url);
          w.location.hash = url.includes("#") ? url.slice(url.indexOf("#")) : "";
        },
      },
      dispatchEvent: (e: Event) => events.push(e.type),
    };
    g.window = w;
    return { replaced, events };
  }

  it("replaces the address (no step in Back) and keeps the query and anchor", () => {
    const { replaced, events } = fakeWindow("#row-3");
    writePlace("tab", "runs");
    expect(replaced).toEqual(["/o/1/b/2/contacts?page=2#row-3&tab=runs"]);
    expect(events).toEqual(["mos-place"]);
    writePlace("tab", "runs");
    expect(replaced).toHaveLength(1);
    writePlace("tab", null);
    expect(replaced.at(-1)).toBe("/o/1/b/2/contacts?page=2#row-3");
  });

  it("adds and takes out panels of a list", () => {
    fakeWindow();
    togglePlaceItem("open", "more-options", true);
    togglePlaceItem("open", "edit-2", true);
    expect(readPlace().values.get("open")).toBe("more-options,edit-2");
    togglePlaceItem("open", "more-options", false);
    togglePlaceItem("open", "edit-2", false);
    expect(readPlace().values.has("open")).toBe(false);
  });
});

function radio(name: string, value: string, form: unknown, extra: Partial<ChoiceField> = {}): ChoiceField {
  const field: ChoiceField = {
    tagName: "INPUT",
    type: "radio",
    name,
    value,
    disabled: false,
    checked: false,
    form,
    closest: () => null,
    click: () => {
      field.checked = true;
    },
    dispatchEvent: () => true,
    ...extra,
  };
  return field;
}
const docOf = (fields: ChoiceField[]) => ({ getElementsByName: (n: string) => fields.filter((f) => f.name === n) });

describe("a form's choices in the address", () => {
  it("keeps radio buttons and lists, not typed words, ticks or own keys", () => {
    expect(keepable(radio("objective", "leads", null))).toBe(true);
    expect(keepable({ ...radio("objective", "leads", null), type: "text" })).toBe(false);
    expect(keepable({ ...radio("objective", "leads", null), type: "checkbox" })).toBe(false);
    expect(keepable(radio("tab", "x", null))).toBe(false);
    expect(keepable(radio("$ACTION_ID", "x", null))).toBe(false);
    expect(keepable(radio("kind", "x".repeat(81), null))).toBe(false);
    expect(keepable(radio("kind", "x", null, { closest: () => ({}) }))).toBe(false);
    // A filter form sent by GET keeps its choices in the ?query instead.
    expect(keepable(radio("licence", "valid", null, { closest: (sel: string) => (sel.includes("get") ? {} : null) }))).toBe(false);
    expect(keepable(radio("kind", "x", null, { disabled: true }))).toBe(false);
    expect(keepable({ ...radio("account", "a", null), tagName: "SELECT", type: undefined })).toBe(true);
    expect(keepable({ ...radio("account", "a", null), tagName: "SELECT", type: undefined, multiple: true })).toBe(false);
    expect(keepable(null)).toBe(false);
  });

  it("only for a field one form on the page has", () => {
    const a = {};
    const b = {};
    const one = [radio("kind", "post", a), radio("kind", "video", a)];
    expect(soleGroup(docOf(one), "kind")).toHaveLength(2);
    const rows = [radio("decision", "yes", a), radio("decision", "yes", b)];
    expect(soleGroup(docOf(rows), "decision")).toBeNull();
    expect(soleGroup(docOf(one), "missing")).toBeNull();
  });

  it("puts a radio choice back by a click, and refuses one that is gone or off", () => {
    const form = {};
    const group = [radio("kind", "post", form, { checked: true }), radio("kind", "video", form), radio("kind", "story", form, { disabled: true })];
    expect(putChoiceBack(group, "video")).toBe(true);
    expect(group[1]!.checked).toBe(true);
    expect(putChoiceBack(group, "story")).toBe(false);
    expect(putChoiceBack(group, "gone")).toBe(false);
  });

  it("puts a list's pick back only when it is one of its options", () => {
    const changes: string[] = [];
    const select = {
      ...radio("account", "a1", null),
      tagName: "SELECT",
      type: undefined,
      options: [
        { value: "a1", disabled: false },
        { value: "a2", disabled: false },
        { value: "a3", disabled: true },
      ],
      dispatchEvent: (e: Event) => {
        changes.push(e.type);
        return true;
      },
    } as ChoiceField;
    expect(putChoiceBack([select], "a2")).toBe(true);
    expect(select.value).toBe("a2");
    expect(changes).toEqual(["change"]);
    expect(putChoiceBack([select], "a3")).toBe(false);
    expect(putChoiceBack([select], "zz")).toBe(false);
  });
});
