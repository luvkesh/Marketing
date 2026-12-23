import { describe, expect, it } from "vitest";

import { auditActionLabel, auditActor } from "@/lib/audit-log";
import {
  consentNow,
  everyoneLabel,
  existsLine,
  formatPhone,
  importLines,
  reach,
  retagLine,
  suppressionRow,
  tagsOf,
  timelineTone,
  unreachableBadge,
  type ChannelState,
  type Suppression,
  type TimelineItem,
} from "@/lib/contacts";
import { leadReach, splitByRealm } from "@/lib/leads";

// Customer bug hunt (2026-12-22): contacts, consent and leads as customers read them.
const state = (why: ChannelState["why"], extra: Partial<ChannelState> = {}): ChannelState => ({
  reachable: why === null,
  why,
  consent: null,
  suppressed: null,
  suppressed_by_person: false,
  ...extra,
});
const optOut = (method: string): ChannelState["consent"] => ({
  id: "c1",
  channel: "email",
  status: "opted_out",
  method,
  evidence: "",
  notice_version: null,
  occurred_at: "2026-12-22T10:00:00Z",
  recorded_at: "2026-12-22T10:00:00Z",
  source_ref: null,
});

describe("contacts as customers read them", () => {
  it("drops a typed # from a tag (t2-15)", () => {
    expect(tagsOf("#Hot Lead, ##vip, goa, #")).toEqual(["hot lead", "vip", "goa"]);
  });

  it("says a removed tag was not there, not that they already had it (t2-14)", () => {
    const r = { matched: 3, changed: 0, unchanged: 3, too_many_tags: 0, not_found: 0 };
    expect(retagLine(r, true)).toBe("Tags changed on 0 contacts, 3 contacts did not have them.");
    expect(retagLine(r)).toBe("Tags changed on 0 contacts, 3 contacts already had them.");
  });

  it("words the everyone choice for one (t2-25)", () => {
    expect(everyoneLabel(1, true)).toBe("The 1 that matches");
    expect(everyoneLabel(2, true)).toBe("All 2 that match");
    expect(everyoneLabel(5, false)).toBe("All 5");
  });

  it("counts the rows taken in, and skipped rows apart, with plurals (t2-16)", () => {
    const r = {
      import_id: "i",
      rows: 7,
      created: 2,
      updated: 1,
      unchanged: 0,
      repeated: 1,
      consented: {},
      without_evidence: 1,
      suppressed: 1,
      invalid: [{ line: 4, reason: "that is not a plain email address" }],
      invalid_count: 3,
      ignored_columns: ["City"],
    };
    const out = importLines(r);
    expect(out.ok).toBe("Imported 4 rows, skipped 3.");
    expect(out.details).toContain("1 row had an opt-in without evidence or a notice: not reachable.");
    expect(out.details).toContain("1 row is on the do-not-contact list and stays there.");
    expect(out.details).toContain("Columns not read: City.");
    expect(importLines({ ...r, rows: 1, created: 1, updated: 0, invalid_count: 0, invalid: [], without_evidence: 0, suppressed: 0, ignored_columns: [] }).ok).toBe(
      "Imported 1 row.",
    );
  });

  it("writes Indian and North American numbers the way people read them (t2-17, t4-23)", () => {
    expect(formatPhone("+919845012345")).toBe("+91 98450 12345");
    expect(formatPhone("+14155552671")).toBe("+1 415 555 2671");
    expect(formatPhone("+442079460958")).toBe("+442079460958");
  });

  it("names the address another contact has, and whose it is (t2-19)", () => {
    expect(existsLine({ field: "phone", contact_id: "x", name: "Asha Rao" })).toBe(
      "This brand already has a contact with that phone number (Asha Rao). Search for it in the list to open them.",
    );
    expect(existsLine(undefined)).toContain("with that address.");
  });

  it("shows a WhatsApp block with the phone and the reason typed (t2-4)", () => {
    const contact = { email: "ravi@example.in", phone: "+919812345678" } as Suppression["contact"];
    const row = (over: Partial<Suppression>): Suppression =>
      ({ id: "s", channel: "whatsapp", reason: "manual", source: "manual: Asked by phone 🙏", created_at: "", contact, ...over }) as Suppression;
    expect(suppressionRow(row({}))).toEqual({ label: "Added by a person", address: "+91 98123 45678", note: "Asked by phone 🙏", demo: false });
    expect(suppressionRow(row({ channel: "email", reason: "unsubscribe", source: "opt-out recorded (manual)" }))).toEqual({
      label: "Asked to stop email",
      address: "ravi@example.in",
      note: null,
      demo: false,
    });
    // A sample contact's row is badged; a number typed by hand says so (w1-10).
    const sample = { ...contact, data_realm: "demo" } as Suppression["contact"];
    expect(suppressionRow(row({ contact: sample })).demo).toBe(true);
    expect(suppressionRow(row({ contact: null })).address).toMatch(/^A WhatsApp number added by hand/);
    expect(suppressionRow(row({ contact: null, channel: "email", reason: "hard_bounce" })).address).toBe(
      "An email address no contact of this brand has",
    );
    expect(suppressionRow(row({ channel: "email", reason: "unsubscribe", source: "opt-out recorded (unsubscribe)" })).label).toBe("Unsubscribed");
  });

  it("calls an email stop a person recorded what it is, not an unsubscribe (t2-13)", () => {
    expect(reach(state("suppressed", { suppressed: "unsubscribe", suppressed_by_person: true })).label).toBe("Asked to stop email");
    expect(reach(state("suppressed", { suppressed: "unsubscribe", suppressed_by_person: false })).label).toBe("Unsubscribed");
    // A later opt-in is the newest consent; how they stopped stays the same (t2-13, t4-28).
    const optIn = { ...optOut("manual")!, status: "opted_in" } as ChannelState["consent"];
    expect(reach(state("suppressed", { suppressed: "unsubscribe", suppressed_by_person: true, consent: optIn })).label).toBe(
      "Asked to stop email",
    );
  });

  it("tells asked to stop apart from never agreed in the list (t4-28)", () => {
    const stop = state("suppressed", { suppressed: "whatsapp_opt_out" });
    expect(unreachableBadge({ email: state("no_address"), whatsapp: stop })).toEqual({ label: "Asked to stop", tone: "danger" });
    expect(unreachableBadge({ email: state("no_consent"), whatsapp: stop }).label).toBe("Asked to stop on WhatsApp");
    expect(unreachableBadge({ email: state("no_consent"), whatsapp: state("no_address") })).toEqual({ label: "Has not agreed", tone: "warning" });
  });

  it("does not paint an agreement that changes nothing green (t2-10, t4-12)", () => {
    const item = { at: "", kind: "consent", title: "", detail: null, channel: "email", status: "still_suppressed", ref_type: null, ref_id: null, value_minor: null, currency: null } as TimelineItem;
    expect(timelineTone(item)).toBe("warning");
  });

  it("tells marketing apart from replies to their own messages (t3-17, t4-23)", () => {
    const lines = consentNow({ email: state("no_consent"), whatsapp: state("no_consent") });
    expect(lines[0]!.text).toBe("No marketing agreement, so no marketing email.");
    expect(lines[1]!.text).toContain("Replies to their own messages are allowed for 24 hours.");
  });
});

describe("leads", () => {
  it("marks a lead who asked to stop (t2-3)", () => {
    const stop = { reachable: false, why: "suppressed" as const, suppressed: "unsubscribe" };
    const none = { reachable: false, why: "no_address" as const, suppressed: null };
    expect(leadReach({ email: stop, whatsapp: none })).toEqual({ label: "Do not contact: asked to stop", tone: "danger" });
    expect(leadReach({ email: stop, whatsapp: { reachable: true, why: null, suppressed: null } })?.label).toBe("Email: Unsubscribed");
    expect(leadReach({ email: { reachable: false, why: "no_consent", suppressed: null } })).toBeNull();
    // The label already names the channel: it is not said twice (w1-12).
    const wa = { reachable: false, why: "suppressed" as const, suppressed: "whatsapp_opt_out" };
    expect(leadReach({ email: { reachable: true, why: null, suppressed: null }, whatsapp: wa })?.label).toBe("Asked to stop on WhatsApp");
    const byPhone = { ...stop, suppressed_by_person: true };
    expect(leadReach({ email: byPhone, whatsapp: { reachable: true, why: null, suppressed: null } })?.label).toBe("Asked to stop email");
  });

  it("keeps sample leads apart from live ones (t2-3)", () => {
    const out = splitByRealm([{ id: 1, data_realm: "live" }, { id: 2, data_realm: "demo" }, { id: 3, data_realm: "live" }]);
    expect(out.live.map((l) => l.id)).toEqual([1, 3]);
    expect(out.demo.map((l) => l.id)).toEqual([2]);
  });
});

describe("activity history (t2-22)", () => {
  it("reads contact and shop actions in plain words", () => {
    expect(auditActionLabel("contacts.contact_added")).toBe("Contact added");
    expect(auditActionLabel("commerce.orders_received")).toBe("Orders received from your shop");
    expect(auditActionLabel("data_export.requested")).toBe("Data export requested");
  });

  it("credits work done with a shop's API key to the key", () => {
    expect(auditActor("api_key")).toBe("An API key");
    expect(auditActor("system")).toBe("The app");
    expect(auditActor("something new")).toBe("The app");
  });
});
