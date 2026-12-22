import { describe, expect, it } from "vitest";

import { CLAIM_DONE, CLAIM_STATUS_LABEL, claimDecision, claimProblem, ownClaimMessage, parseEvidence } from "@/lib/claims";
import { PROFILE_FIELD_SOURCE, languageNames, profileFromForm, unique } from "@/lib/company-profile";
import { doneNotice } from "@/lib/done-notice";
import { languageCodesOf } from "@/lib/languages";
import { NAV } from "@/lib/nav";
import { marginReason, productProblem, productReason, readAmount } from "@/lib/products";

const previous = {
  website: "alpha.example",
  instagram: "alpha.travels",
  seasonality: [{ period: "Oct-Nov", effect: "peak" }],
  existing_marketing_assets: ["Brochure"],
  languages: ["English", "Hindi"],
  legal_identity: "Alpha Pvt Ltd",
  industry: "Travel",
  business_models: ["b2c"],
  sales_channels: ["Website"],
  unique_selling_propositions: [],
  strengths: [],
  weaknesses: [],
} as const;

function form(fields: Record<string, string | string[]>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) for (const x of Array.isArray(v) ? v : [v]) f.append(k, x);
  return f;
}

describe("Company profile save (T4-01, T4-06, T4-12)", () => {
  it("keeps the website, Instagram name and every field the form does not show", () => {
    const saved = profileFromForm(structuredClone(previous) as never, form({ industry: "Online travel" }), null);
    expect(saved.website).toBe("alpha.example");
    expect(saved.instagram).toBe("alpha.travels");
    expect(saved.seasonality).toEqual(previous.seasonality);
    expect(saved.existing_marketing_assets).toEqual(["Brochure"]);
    expect(saved.industry).toBe("Online travel");
    // Every profile field is either on the form or carried; none is left out of the body.
    const kept = Object.entries(PROFILE_FIELD_SOURCE)
      .filter(([, source]) => source !== "form")
      .map(([key]) => key);
    for (const key of kept) expect(saved).toHaveProperty(key);
    expect(Object.keys(saved).sort()).toEqual(Object.keys(PROFILE_FIELD_SOURCE).sort());
  });

  it("takes its languages from Languages and markets, or keeps its own when none are chosen there", () => {
    expect(profileFromForm(structuredClone(previous) as never, form({}), ["en-IN", "ta-IN"]).languages).toEqual(["English", "Tamil"]);
    expect(profileFromForm(structuredClone(previous) as never, form({}), null).languages).toEqual(["English", "Hindi"]);
    expect(languageNames(["hi-IN", "hi-IN", "xx-YY"])).toEqual(["Hindi", "xx-YY"]);
  });

  it("saves each list value once", () => {
    const saved = profileFromForm(undefined, form({ sales_channels: " Website , website,, App ", strengths: "Fast\nfast\n\nCheap" }), null);
    expect(saved.sales_channels).toEqual(["Website", "App"]);
    expect(saved.strengths).toEqual(["Fast", "Cheap"]);
    expect(unique(["Hindi", "Hindi", "🙂"])).toEqual(["Hindi", "🙂"]);
  });

  it("maps setup's language names to the codes Languages and markets keeps", () => {
    expect(languageCodesOf(["English", " hindi ", "Arabic", "Hindi", "தமிழ்"])).toEqual(["en-IN", "hi-IN", "ta-IN"]);
  });
});

describe("Approved statements (T4-02, T4-09, T4-20)", () => {
  it("says plainly why the writer cannot decide their own statement", () => {
    expect(ownClaimMessage("creator_cannot_approve", { only_approver: true })).toMatch(/tick that you're the only approver/);
    expect(ownClaimMessage("creator_cannot_approve", { only_approver: true })).toMatch(/invite a teammate/i);
    expect(ownClaimMessage("creator_cannot_approve", { only_approver: false })).toBe(
      "You wrote or sent this statement, so someone else on your team must approve or reject it.",
    );
    expect(ownClaimMessage("evidence_required", null)).toBeNull();
  });

  it("offers a lone writer Approve behind the tick, never Reject (ADR-030)", () => {
    const waiting = { status: "pending_approval", you_may_decide: false, you_may_self_approve: false };
    expect(claimDecision({ ...waiting, you_may_self_approve: true }, true)).toBe("self_approve");
    expect(claimDecision({ ...waiting, you_may_decide: true }, true)).toBe("decide");
    expect(claimDecision({ ...waiting, you_may_decide: true }, false)).toBeNull();
    expect(claimDecision(waiting, true)).toBe("someone_else");
    expect(claimDecision({ ...waiting, status: "approved", you_may_self_approve: true }, true)).toBeNull();
  });

  it("checks the statement and its countries in the form's own words", () => {
    expect(claimProblem({ claim_text: "  ".trim(), markets: [] })).toBe("Write the statement: at least 3 characters.");
    expect(claimProblem({ claim_text: "Free cancellation", markets: ["IN", "INDIA"] })).toMatch(/two-letter country codes such as IN or AE/);
    expect(claimProblem({ claim_text: "Free cancellation", markets: ["IN", "AE"] })).toBeNull();
  });

  it("names statuses in words and reads the evidence kind as the hint writes it", () => {
    expect(CLAIM_STATUS_LABEL.pending_approval).toBe("Waiting for approval");
    expect(parseEvidence("internal data: fares.xlsx")).toEqual([{ kind: "internal_data", ref: "fares.xlsx" }]);
    expect(parseEvidence("Internal_Data: fares.xlsx")).toEqual([{ kind: "internal_data", ref: "fares.xlsx" }]);
  });
});

describe("Notes after an action (T4-21)", () => {
  it("shows only known words", () => {
    expect(doneNotice("sent", CLAIM_DONE)).toBe(CLAIM_DONE.sent);
    expect(doneNotice(["approved", "x"], CLAIM_DONE)).toBe(CLAIM_DONE.approved);
    expect(doneNotice("toString", CLAIM_DONE)).toBeNull();
    expect(doneNotice(undefined, CLAIM_DONE)).toBeNull();
  });
});

describe("Products (T4-13, T4-16)", () => {
  it("calls a 15-digit price too large, not a decimals problem", () => {
    expect(readAmount("999999999999999", "INR", "The price")).toEqual({ error: "The price is too large." });
    expect(readAmount("10.005", "INR", "The price")).toEqual({ error: "The price has more decimals than INR allows." });
  });

  it("uses the form's words", () => {
    expect(marginReason("unit cost missing")).toBe("your cost not set");
    expect(productProblem({ sku: "", name: "Goa", currency: "INR" })).toMatch(/product code \(SKU\)/);
    expect(productProblem({ sku: "G", name: "Goa", currency: "RS" })).toBe("Use a three-letter currency code such as INR.");
    expect(productReason("Currency: 'ZZZ' is not a currency code (ISO 4217), for example INR or USD")).toBe(
      "Use a three-letter currency code such as INR.",
    );
    expect(productReason("Sku can't be empty.")).toBe("Product code (SKU) can't be empty.");
  });
});

describe("Menu (T4-14, T4-19)", () => {
  it("sends 'competitor list' to Competitors, and keeps the short languages label findable", () => {
    const competitors = NAV.find((i) => i.segment === "competitors");
    const catalog = NAV.find((i) => i.segment === "catalog");
    expect(competitors?.aliases).toContain("competitor list");
    expect(catalog?.aliases).not.toContain("competitor list");
    const languages = NAV.find((i) => i.segment === "languages");
    expect(languages?.label).toBe("Languages & markets");
    expect(languages?.aliases).toContain("languages and markets");
  });
});
