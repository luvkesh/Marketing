import { describe, expect, it } from "vitest";

import {
  apiFilter,
  consentLine,
  filterOf,
  longTag,
  repeatedLine,
  listHref,
  sampleTags,
  narrowed,
  pageLine,
  retagLine,
  timelineHref,
  timelineTone,
  type TimelineItem,
} from "@/lib/contacts";

const item = (fields: Partial<TimelineItem>): TimelineItem => ({
  at: "2026-12-19T10:00:00Z",
  kind: "email",
  title: "Email sent",
  detail: null,
  channel: null,
  status: null,
  ref_type: null,
  ref_id: null,
  value_minor: null,
  currency: null,
  ...fields,
});

describe("contact list filters", () => {
  it("reads the address and drops anything odd", () => {
    expect(filterOf({ q: " Asha ", tag: "GOA", reach: "no-email", page: "3" })).toEqual({
      q: "Asha",
      tag: "goa",
      reach: "no-email",
      page: 3,
    });
    expect(filterOf({ reach: "sms", page: "-1" })).toEqual({ q: "", tag: "", reach: "", page: 1 });
    expect(filterOf({ page: "99999" }).page).toBe(1);
    expect(filterOf({ page: ["2", "5"] }).page).toBe(2);
  });

  it("asks the API for who can and cannot be reached", () => {
    expect(apiFilter(filterOf({ reach: "email" }))).toEqual({ reachable_on: "email", data_realm: "live" });
    expect(apiFilter(filterOf({ reach: "no-whatsapp", q: "98765" }))).toEqual({
      q: "98765",
      unreachable_on: "whatsapp",
      data_realm: "live",
    });
    expect(apiFilter(filterOf({}))).toEqual({ data_realm: "live" });
    expect(narrowed(filterOf({}))).toBe(false);
    expect(narrowed(filterOf({ tag: "vip" }))).toBe(true);
  });

  it("lists real or sample contacts, as the counts above the list do (tester-e #4)", () => {
    const sample = filterOf({ tag: "sample", data: "demo" });
    expect(sample.sample).toBe(true);
    expect(apiFilter(sample)).toEqual({ tag: "sample", data_realm: "demo" });
    expect(listHref("/o/1/b/2", sample, 2)).toBe("/o/1/b/2/contacts?tag=sample&page=2&data=demo");
    expect(filterOf({ data: "other" }).sample).toBeUndefined();
    expect(sampleTags({ total: 2, tags: { goa: 2 } })).toEqual({ goa: 2 });
    expect(sampleTags({ total: 2 })).toEqual({});
  });

  it("keeps the filters in every link, and the page from 2 on", () => {
    const f = filterOf({ q: "a b", tag: "goa", reach: "email" });
    expect(listHref("/o/1/b/2", f)).toBe("/o/1/b/2/contacts?q=a+b&tag=goa&reach=email");
    expect(listHref("/o/1/b/2", f, 2)).toBe("/o/1/b/2/contacts?q=a+b&tag=goa&reach=email&page=2");
    expect(listHref("/o/1/b/2", filterOf({}), 1, "contacts/export")).toBe("/o/1/b/2/contacts/export");
  });

  it("says which part of the list is shown", () => {
    expect(pageLine(40, 1, 40)).toEqual({ line: "", newer: null, older: null });
    expect(pageLine(1204, 2, 100)).toEqual({ line: "Contacts 101 to 200 of 1,204, newest first.", newer: 1, older: 3 });
    expect(pageLine(1204, 13, 4)).toEqual({ line: "Contacts 1,201 to 1,204 of 1,204, newest first.", newer: 12, older: null });
    expect(pageLine(10, 3, 0)).toEqual({ line: "", newer: 1, older: null });
  });
});

describe("bulk tags", () => {
  it("says what changed in one sentence", () => {
    expect(retagLine({ matched: 0, changed: 0, unchanged: 0, too_many_tags: 0, not_found: 0 })).toBe(
      "No contacts matched, so nothing changed.",
    );
    expect(retagLine({ matched: 4, changed: 2, unchanged: 1, too_many_tags: 1, not_found: 0 })).toBe(
      "Tags changed on 2 contacts, 1 contact already had them, 1 contact left as they were (20 tags is the most).",
    );
  });
});

describe("contact timeline", () => {
  it("colours what went wrong and what went well", () => {
    expect(timelineTone(item({ kind: "email_event", status: "bounce" }))).toBe("danger");
    expect(timelineTone(item({ kind: "order", status: "paid" }))).toBe("success");
    expect(timelineTone(item({ kind: "order", status: "refunded" }))).toBe("danger");
    expect(timelineTone(item({ kind: "consent", status: "opted_in" }))).toBe("success");
    expect(timelineTone(item({ kind: "email", status: "skipped" }))).toBe("warning");
    expect(timelineTone(item({ kind: "contact_added" }))).toBe("neutral");
  });

  it("links emails and broadcasts to their pages", () => {
    expect(timelineHref("/o/1/b/2", item({ ref_type: "email_campaign", ref_id: "c1" }))).toBe("/o/1/b/2/email/c1");
    expect(timelineHref("/o/1/b/2", item({ ref_type: "whatsapp_broadcast", ref_id: "w1" }))).toBe(
      "/o/1/b/2/whatsapp/broadcasts/w1",
    );
    expect(timelineHref("/o/1/b/2", item({ ref_type: "customer_order", ref_id: "o1" }))).toBeNull();
  });
});

describe("contact forms", () => {
  it("refuses a tag longer than the API keeps, in the form's words", () => {
    expect(longTag(["vip", "x".repeat(40)])).toBeUndefined();
    expect(longTag(["vip", "y".repeat(45)])).toBe(`Each tag can be at most 40 characters. "${"y".repeat(24)}…" has 45.`);
  });

  it("says an opt-in leaves a do-not-contact entry in place", () => {
    expect(consentLine("opted_in", { reachable: true, why: null })).toBe("Recorded that they agreed.");
    expect(consentLine("opted_in", { reachable: false, why: "suppressed" })).toMatch(/still on the do-not-contact list, so nothing is sent/);
    expect(consentLine("opted_out", { reachable: false, why: "suppressed" })).toMatch(/asked to stop/);
  });

  it("counts an import's rows that repeat a contact named earlier in the file", () => {
    const r = { rows: 12, created: 7, updated: 0, unchanged: 0, invalid_count: 3 };
    expect(repeatedLine(r)).toEqual(["2 rows named a contact an earlier row already named, so they were merged into those contacts."]);
    expect(repeatedLine({ ...r, rows: 11 })[0]).toMatch(/^1 row named/);
    expect(repeatedLine({ ...r, rows: 10 })).toEqual([]);
  });
});
