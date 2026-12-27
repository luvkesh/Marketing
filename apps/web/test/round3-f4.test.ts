import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { evidenceText, LIFTED_LINE, liftedLine, methodLabel, METHOD_LABEL } from "@/lib/contacts";

const source = (path: string) => readFileSync(new URL(`../app/o/[org]/b/[brand]/${path}`, import.meta.url), "utf8");

describe("taking an entry off the do-not-contact list (r2-01)", () => {
  it("says so above the list, where the answer survives the row leaving", () => {
    expect(liftedLine("email")).toBe(LIFTED_LINE);
    expect(liftedLine(["whatsapp"])).toBe(LIFTED_LINE);
    expect(liftedLine(undefined)).toBeNull();
    expect(liftedLine("sms")).toBeNull();
    expect(LIFTED_LINE).toContain("Marketing still waits until they agree again");
  });

  it("redirects to the list with the channel, and the page reads it", () => {
    expect(source("contacts/actions.ts")).toMatch(/redirect\(`\$\{root\(org, brand\)\}\?lifted=\$\{channel\}#suppressions`\)/);
    const page = source("contacts/page.tsx");
    expect(page).toContain("liftedLine(search.lifted)");
    expect(page).toContain("liftSuppression.bind(null, org, brand, s.id, s.channel)");
  });
});

describe("how a consent was given, in words (r2-02)", () => {
  it("names every way a customer agrees or stops", () => {
    for (const method of ["resubscribe", "whatsapp_start", "marketing_stopped"]) {
      expect(METHOD_LABEL[method], method).toBeTruthy();
      expect(methodLabel(method)).not.toBe(method);
    }
  });

  it("writes an old record's bare campaign id as words", () => {
    expect(evidenceText("unsubscribe page of email campaign 01a2a84e-0688-73f3-8a8d-af9c4b1c7f52")).toBe(
      "unsubscribe page of an email campaign",
    );
    expect(evidenceText("Asked by phone on 14 Dec")).toBe("Asked by phone on 14 Dec");
    expect(source("contacts/[contact]/page.tsx")).toContain("{evidenceText(h.evidence)}");
  });
});

describe("Approvals lists only website changes the reader may decide (r2-03)", () => {
  it("uses the same rule as Home and the top bar, and shows the reader's failed ones apart", () => {
    const page = source("approvals/page.tsx");
    expect(page).toContain("reviewsWaiting(inReview, rights, me.id)");
    expect(page).toMatch(/reviews\.forYou\.map/);
    expect(page).toMatch(/reviews\.toFix\.map/);
    expect(page).toContain("Edit and check again");
    expect(page).not.toMatch(/inReview\.map/);
  });
});

describe("Approvals on a small phone (r5-03, r5-05)", () => {
  it("keeps the status tabs to the library's own rule", () => {
    expect(source("approvals/page.tsx")).not.toContain("mos-segmented-wrap");
  });

  it("lands on the decision's answer after a decision", () => {
    const actions = source("approvals/actions.ts");
    const decided = actions.match(/\?decided=[^`]*`/g) ?? [];
    expect(decided.length).toBeGreaterThan(0);
    for (const target of decided) expect(target).toMatch(/#decided`$/);
    expect(source("approvals/page.tsx")).toContain('id="decided"');
  });
});

describe("Export names the person by the name they gave (r1-02)", () => {
  it("prints the name, and the email where there is none", () => {
    const page = source("export/page.tsx");
    expect(page).toContain("e.requested_by_name?.trim() || e.requested_by_email");
    expect(page).toContain("deletion.requested_by_name?.trim() || deletion.requested_by_email");
  });
});
