import { describe, expect, it } from "vitest";

import { reach, sourceLabel, suppressionLabel, summaryLine, tagsOf, type ChannelState } from "@/lib/contacts";
import {
  adaptationLabel,
  audienceNow,
  campaignBadge,
  campaignWhen,
  NOBODY_TO_EMAIL,
  recipientStatus,
  campaignDone,
  halfCount,
  campaignStatus,
  cancellable,
  countsLine,
  domainLine,
  IN_FLIGHT,
  TEST_OPEN,
  TEST_STATUS,
  testable,
  usableSender,
  waitingForTime,
  type CampaignStatus,
  type Sender,
} from "@/lib/email";

const state = (over: Partial<ChannelState>): ChannelState => ({
  reachable: false,
  why: null,
  consent: null,
  suppressed: null,
  suppressed_by_person: false,
  ...over,
});

describe("contacts", () => {
  it("says why a contact cannot be reached", () => {
    expect(reach(state({ reachable: true }))).toEqual({ label: "Can be reached", tone: "success" });
    expect(reach(state({ why: "no_consent" })).label).toBe("Has not agreed");
    expect(reach(state({ why: "no_address" })).tone).toBe("neutral");
    expect(reach(state({ why: "opted_out" })).tone).toBe("danger");
    expect(reach(state({ why: "suppressed", suppressed: "hard_bounce" })).label).toBe("Bounced for good");
    expect(reach(undefined).label).toBe("No address");
    expect(suppressionLabel("complaint")).toBe("Marked as spam");
    expect(suppressionLabel("something_new")).toBe("something_new");
  });

  it("reads tags as typed and counts the reachable", () => {
    expect(tagsOf(" Monsoon, delhi ,, monsoon ")).toEqual(["monsoon", "delhi"]);
    expect(tagsOf("")).toEqual([]);
    expect(summaryLine(1, { email: 1 })).toBe("1 contact, 1 can be emailed");
    expect(summaryLine(12040, { email: 9800, whatsapp: 0 })).toBe("12,040 contacts, 9,800 can be emailed, 0 on WhatsApp");
  });
});

describe("email campaigns", () => {
  it("names statuses and counts only what has recipients", () => {
    expect(campaignStatus("awaiting_approval").label).toBe("Waiting for approval");
    expect(campaignStatus("new_status")).toEqual({ label: "new_status", tone: "neutral" });
    expect(IN_FLIGHT.has("sending")).toBe(true);
    expect(IN_FLIGHT.has("sent")).toBe(false);
    const counts = { pending: 0, sending: 0, sent: 1200, failed: 1, unknown: 2, skipped: 3 };
    expect(countsLine(counts)).toBe("1,200 sent, 2 unknown, 1 failed, 3 skipped");
    expect(countsLine({ ...counts, sent: 0, failed: 0, unknown: 0, skipped: 0 })).toBe("No recipients yet");
    expect(countsLine(null)).toBe("");
  });

  it("offers only connected senders with a domain, and says what the domain lacks", () => {
    const domain = { domain: "news.example", spf: true, dkim: false, dmarc: true, ready: false, detail: "DKIM not found for the domain" };
    expect(domainLine(domain)).toEqual({
      label: "news.example: DKIM not found for the domain",
      short: "Not ready",
      tone: "danger",
    });
    expect(domainLine({ ...domain, dkim: true, ready: true })).toEqual({
      label: "news.example: sender checks in place (SPF, DKIM and DMARC)",
      short: "Ready to send",
      tone: "success",
    });
    expect(domainLine(null).tone).toBe("danger");
    const sender: Sender = {
      account_id: "a",
      platform: "simulated_email",
      display_name: "News",
      status: "connected",
      data_realm: "demo",
      domain,
      problem: null,
    };
    expect(usableSender(sender)).toBe(true);
    expect(usableSender({ ...sender, domain: null })).toBe(false);
    expect(usableSender({ ...sender, status: "revoked" })).toBe(false);
  });

  it("names an email by its subject", () => {
    expect(adaptationLabel({ format: "newsletter", copy: { subject: "Monsoon fares" } })).toBe("Monsoon fares (newsletter)");
    expect(adaptationLabel({ format: "campaign_email", copy: {} })).toBe("Untitled email (campaign email)");
  });

  it("says how a contact came to be", () => {
    expect(sourceLabel("whatsapp")).toBe("wrote to the brand on WhatsApp");
    expect(sourceLabel("import")).toBe("imported");
  });
});

describe("email extras", () => {
  const now = new Date("2027-01-05T04:30:00Z");
  const row = (over: Partial<{ status: string; batches: number; send_at: string | null }>) =>
    ({ status: "queued", batches: 0, send_at: null, ...over }) as Parameters<typeof campaignBadge>[0];

  it("shows a campaign waiting for its set time as scheduled", () => {
    expect(campaignBadge(row({ send_at: "2027-01-05T10:00:00Z" }), now)).toEqual({ label: "Scheduled", tone: "info" });
    expect(waitingForTime(row({ send_at: "2027-01-05T10:00:00Z" }), now)).toBe(true);
    // Its time passed, or a batch went: the campaign's own status.
    expect(campaignBadge(row({ send_at: "2027-01-05T04:00:00Z" }), now).label).toBe("Queued");
    expect(campaignBadge(row({ send_at: "2027-01-05T10:00:00Z", batches: 1, status: "sending" }), now).label).toBe("Sending");
    expect(campaignBadge(row({ status: "awaiting_approval", send_at: "2027-01-05T10:00:00Z" }), now).label).toBe(
      "Waiting for approval",
    );
  });

  it("offers a test only before anything has gone", () => {
    expect(testable(row({ status: "draft" }))).toBe(true);
    expect(testable(row({ status: "queued" }))).toBe(true);
    expect(testable(row({ status: "sending", batches: 1 }))).toBe(false);
    expect(testable(row({ status: "sent", batches: 2 }))).toBe(false);
    expect(testable(row({ status: "cancelled" }))).toBe(false);
  });

  it("names every test send state", () => {
    expect(Object.keys(TEST_STATUS).sort()).toEqual(["awaiting_approval", "failed", "queued", "sending", "sent", "unknown"]);
    expect([...TEST_OPEN].every((s) => s in TEST_STATUS)).toBe(true);
  });
});

describe("campaign send and cancel", () => {
  it("lets a draft or a campaign on its way be cancelled, not a finished one", () => {
    expect(cancellable("draft")).toBe(true);
    expect(cancellable("queued")).toBe(true);
    expect(cancellable("sending")).toBe(true);
    expect(cancellable("sent")).toBe(false);
    expect(cancellable("cancelled")).toBe(false);
  });

  it("says what happened after Send or Cancel, singular for one recipient", () => {
    expect(campaignDone("queued", 1)).toBe("Queued for 1 recipient. It goes out in batches.");
    expect(campaignDone(["queued"], 3)).toBe("Queued for 3 recipients. It goes out in batches.");
    expect(campaignDone("scheduled", 2)).toBe("Scheduled for 2 recipients.");
    expect(campaignDone("approval", 2)).toMatch(/^Waiting for approval/);
    expect(campaignDone("cancelled", 2)).toBe("Cancelled. Recipients not reached yet are skipped.");
    expect(campaignDone("discarded", 0)).toBe("Draft cancelled. It will not be sent.");
    expect(campaignDone("other", 2)).toBeNull();
    expect(campaignDone(undefined, 2)).toBeNull();
  });

  it("drops the confirmation once the campaign has moved on", () => {
    const now = new Date("2026-12-22T10:00:00Z");
    const row = (status: CampaignStatus, send_at: string | null = null, batches = 0) => ({ status, batches, send_at });
    expect(campaignDone("queued", 4, row("queued"), now)).toMatch(/^Queued for 4/);
    expect(campaignDone("queued", 4, row("sending", null, 1), now)).toMatch(/^Queued for 4/);
    expect(campaignDone("queued", 4, row("sent", null, 1), now)).toBeNull();
    expect(campaignDone("scheduled", 4, row("queued", "2026-12-23T10:00:00Z"), now)).toMatch(/^Scheduled/);
    expect(campaignDone("scheduled", 4, row("sending", "2026-12-22T09:00:00Z", 1), now)).toBeNull();
    expect(campaignDone("approval", 4, row("awaiting_approval"), now)).toMatch(/^Waiting for approval/);
    expect(campaignDone("approval", 4, row("queued"), now)).toBeNull();
    expect(campaignDone("cancelled", 4, row("cancelled"), now)).toMatch(/^Cancelled/);
    // A cancel that came too late says so while the campaign stays finished.
    expect(campaignDone("finished", 4, row("sent", null, 1), now)).toMatch(/had already finished/);
    expect(campaignDone("finished", 4, row("sending", null, 1), now)).toBeNull();
  });

  it("shows a provider count as not reported until the provider reports", () => {
    expect(halfCount(null)).toBe("Not reported yet");
    expect(halfCount(undefined)).toBe("Not reported yet");
    expect(halfCount(0)).toBe("0");
    expect(halfCount(2)).toBe("2");
  });
});

describe("campaign wording (t5-16, t5-17, t5-20)", () => {
  const now = new Date("2026-12-22T17:30:00Z");
  it("calls a campaign nobody could get 'Nobody to email', not failed", () => {
    const row = { status: "failed" as const, batches: 1, send_at: null };
    expect(campaignBadge({ ...row, reason: `${NOBODY_TO_EMAIL} everyone opted out.` }, now)).toEqual({ label: "Nobody to email", tone: "neutral" });
    expect(campaignBadge({ ...row, reason: "Held more than a day past its set time." }, now).label).toBe("Failed");
  });
  it("lists a scheduled campaign by when it goes", () => {
    const when = (iso: string) => iso.slice(11, 16);
    const base = { batches: 0, requested_at: "2026-12-22T17:48:00Z", created_at: "2026-12-22T17:40:00Z" };
    expect(campaignWhen({ ...base, status: "queued", send_at: "2026-12-22T17:59:00Z" }, when, now)).toBe("goes 17:59");
    expect(campaignWhen({ ...base, status: "sent", send_at: null }, when, now)).toBe("asked 17:48");
    expect(campaignWhen({ ...base, status: "draft", send_at: null, requested_at: null }, when, now)).toBe("written 17:40");
  });
  it("shows what happened to a recipient after sending", () => {
    expect(recipientStatus({ status: "sent", events: ["delivery", "unsubscribe"] }).label).toBe("Unsubscribed");
    expect(recipientStatus({ status: "sent", events: ["delivery"] }).label).toBe("Delivered");
    expect(recipientStatus({ status: "sent", events: [] }).label).toBe("Sent");
    expect(recipientStatus({ status: "skipped" }).label).toBe("Skipped");
  });
});

describe("the new campaign's audience line", () => {
  const summary = { reachable: { email: 1 }, demo: { total: 3, reachable: { email: 2 } } };
  it("counts the contacts the chosen kind of provider sends to (w1-4)", () => {
    expect(audienceNow([{ data_realm: "live" }], summary)).toBe(" (1 now)");
    expect(audienceNow([{ data_realm: "demo" }], summary)).toBe(
      " (2 sample contacts now: the simulated provider sends only to sample contacts)",
    );
    expect(audienceNow([{ data_realm: "demo" }], { reachable: {}, demo: { total: 2, reachable: {} } })).toBe(
      " (0 sample contacts now: the simulated provider sends only to sample contacts)",
    );
    expect(audienceNow([{ data_realm: "live" }, { data_realm: "demo" }], summary)).toBe(
      " (1 now, or 2 sample contacts through the simulated provider)",
    );
    expect(audienceNow([], summary)).toBe("");
    expect(audienceNow([{ data_realm: "live" }], null)).toBe("");
  });
});
