import { describe, expect, it } from "vitest";

import { evidenceText, parseEvidence, validLine } from "@/lib/claims";
import { resultsName } from "@/lib/kpi-names";
import { readAmount } from "@/lib/products";

describe("a product's price field", () => {
  it("gives each kind of wrong amount its own reason", () => {
    expect(readAmount("", "INR", "The price")).toEqual({ minor: null });
    expect(readAmount("1,299.50", "INR", "The price")).toEqual({ minor: 129950 });
    expect(readAmount("abc", "INR", "The price")).toEqual({ error: "The price is not a number. Write it like 1299.50." });
    expect(readAmount("-5", "INR", "Your cost")).toEqual({ error: "Your cost cannot be below zero." });
    expect(readAmount("99999999999999999999", "INR", "The price")).toEqual({ error: "The price is too large." });
    expect(readAmount("10.005", "INR", "The price")).toEqual({ error: "The price has more decimals than INR allows." });
    expect(readAmount("1.299,50", "EUR", "The price")).toEqual({
      error: "The price has its commas in the wrong places. Write it like 1299.50.",
    });
  });
});

describe("a statement's evidence and dates", () => {
  it("splits a link from its description", () => {
    expect(parseEvidence("https://example.test/a — The survey")).toEqual([
      { kind: "url", ref: "https://example.test/a", description: "The survey" },
    ]);
    const text = "https://example.test/a — The survey\nstudy: Nielsen 2026 — panel of 2,000";
    expect(evidenceText(parseEvidence(text))).toBe(text);
  });

  it("words the dates it applies", () => {
    expect(validLine("2027-01-01", "2027-05-01")).toBe("Valid 1 Jan 2027 to 1 May 2027");
    expect(validLine("2027-01-01", null)).toBe("Valid from 1 Jan 2027");
    expect(validLine(null, "2027-05-01")).toBe("Valid until 1 May 2027");
    expect(validLine(null, null)).toBe("");
  });
});

describe("a number's name in saved reports", () => {
  it("is the plain name Results uses, before the registry's", () => {
    expect(resultsName("first_party_roas", "Return on ad spend (first-party attributed)")).not.toBe(
      "Return on ad spend (first-party attributed)",
    );
    expect(resultsName("made_up_number", "Registry name")).toBe("Registry name");
    expect(resultsName("made_up_number")).toBe("made up number");
  });
});
