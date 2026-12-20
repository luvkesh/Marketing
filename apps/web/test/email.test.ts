import { describe, expect, it } from "vitest";

import { reach, sourceLabel, suppressionLabel, summaryLine, tagsOf, type ChannelState } from "@/lib/contacts";
import { adaptationLabel, campaignStatus, countsLine, domainLine, IN_FLIGHT, usableSender, type Sender } from "@/lib/email";

const state = (over: Partial<ChannelState>): ChannelState => ({
  reachable: false,
  why: null,
  consent: null,
  suppressed: null,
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
