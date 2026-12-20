import { describe, expect, it } from "vitest";

import {
  apiFilter,
  filterOf,
  listHref,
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
    expect(apiFilter(filterOf({ reach: "email" }))).toEqual({ reachable_on: "email" });
    expect(apiFilter(filterOf({ reach: "no-whatsapp", q: "98765" }))).toEqual({ q: "98765", unreachable_on: "whatsapp" });
    expect(apiFilter(filterOf({}))).toEqual({});
    expect(narrowed(filterOf({}))).toBe(false);
    expect(narrowed(filterOf({ tag: "vip" }))).toBe(true);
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
    expect(pageLine(10, 3, 0)).toEqual({ line: "", newer: 2, older: null });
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
