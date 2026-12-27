import { describe, expect, it } from "vitest";

import { buildDefinition, fieldValue } from "@/lib/audiences";
import { evidenceText, parseEvidence } from "@/lib/claims";
import { formatMinor, toMinor } from "@/lib/money";

describe("toMinor", () => {
  it("parses exact amounts without floats", () => {
    expect(toMinor("1,299.50", "INR")).toBe(129950);
    expect(toMinor("0.1", "INR")).toBe(10);
    expect(toMinor("19.99", "USD")).toBe(1999);
    expect(toMinor("1500", "JPY")).toBe(1500);
    expect(toMinor("1.234", "KWD")).toBe(1234);
    expect(toMinor("2.50", "JPY")).toBeNull();
    expect(toMinor("2.50", "INR")).toBe(250);
    // "2.500" is two thousand five hundred in much of Europe: refused, not guessed (D02).
    expect(toMinor("2.500", "INR")).toBeNull();
    expect(toMinor("2.5000", "INR")).toBe(250);
  });

  it("refuses excess precision and junk", () => {
    expect(toMinor("1.005", "INR")).toBeNull();
    expect(toMinor("abc", "INR")).toBeNull();
    expect(toMinor("1e5", "INR")).toBeNull();
    expect(toMinor("", "INR")).toBeNull();
    expect(toMinor("99999999999999999", "INR")).toBeNull();
  });
});

describe("formatMinor", () => {
  it("formats minor units with Indian grouping", () => {
    expect(formatMinor(12345678, "INR")).toBe("₹1,23,456.78");
    expect(formatMinor(5, "INR")).toBe("₹0.05");
    expect(formatMinor(1500, "JPY", "en-US")).toBe("¥1,500");
    expect(formatMinor(-250, "USD", "en-US")).toBe("-$2.50");
  });
});

describe("parseEvidence", () => {
  it("reads URLs, kinds and descriptions", () => {
    expect(
      parseEvidence(
        "https://example.test/award\ncertification: ISO 27001 — certificate no. 123\nSales data Q3 2026\n\n",
      ),
    ).toEqual([
      { kind: "url", ref: "https://example.test/award" },
      { kind: "certification", ref: "ISO 27001", description: "certificate no. 123" },
      { kind: "note", ref: "Sales data Q3 2026" },
    ]);
  });

  it("treats an unknown kind as part of a note", () => {
    expect(parseEvidence("rumour: heard it somewhere")).toEqual([{ kind: "note", ref: "rumour: heard it somewhere" }]);
  });

  it("round-trips through evidenceText", () => {
    const text = "https://example.test/a\nstudy: Nielsen 2026 — panel of 2,000";
    expect(evidenceText(parseEvidence(text))).toBe(text);
  });
});

describe("buildDefinition", () => {
  it("keeps filled fields and splits lists", () => {
    const values: Record<string, string> = { geographies: "Mumbai, Delhi ,", age_range: "25-40", notes: " " };
    const definition = buildDefinition((k) => values[k] ?? "");
    expect(definition).toEqual({ geographies: ["Mumbai", "Delhi"], age_range: "25-40" });
    expect(fieldValue(definition, "geographies")).toBe("Mumbai, Delhi");
    expect(fieldValue(definition, "interests")).toBe("");
  });
});

describe("money is grouped its currency's way", () => {
  it("keeps lakhs for rupees and uses thousands for other currencies", async () => {
    const { moneyLocale } = await import("@/lib/money");
    expect(formatMinor(10000000, "INR")).toBe("₹1,00,000.00");
    expect(formatMinor(10000000, "USD")).toBe("$100,000.00");
    expect(formatMinor(10000000, "EUR")).toBe("€100,000.00");
    expect(moneyLocale("inr")).toBe("en-IN");
    expect(moneyLocale("AED")).toBe("en");
  });
});
