import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { ACTION_NAMES, actionName, DEPARTMENTS, initial } from "@/lib/names";

describe("plain names for the API's keys", () => {
  const catalog = readFileSync(join(__dirname, "../../api/src/mos/governance/catalog.py"), "utf8");

  it("names every action in the catalogue, so none shows as its key in words", () => {
    const keys = [...catalog.matchAll(/ActionType\(\s*"([a-z_]+\.[a-z_]+)"/g)].map((m) => m[1]!);
    expect(keys.length).toBeGreaterThan(30);
    expect(keys.filter((k) => !(k in ACTION_NAMES))).toEqual([]);
  });

  it("names every department", () => {
    const block = /DEPARTMENTS[^=]*= \(([^)]*)\)/.exec(catalog)?.[1] ?? "";
    const keys = [...block.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]!);
    expect(keys.length).toBe(12);
    expect(keys.filter((k) => !(k in DEPARTMENTS))).toEqual([]);
  });
});

describe("initial", () => {
  it("keeps an emoji or an accented letter whole", () => {
    expect(initial("🚀 Café")).toBe("🚀");
    expect(initial("🌶️ Spicy Brand")).toBe("🌶️");
    expect(initial("éclair")).toBe("É");
    expect(initial("e\u0301clair")).toBe("E\u0301");
  });

  it("uses the first letter in capitals, and ? for no name", () => {
    expect(initial("aertrip")).toBe("A");
    expect(initial("  zeta")).toBe("Z");
    expect(initial("   ")).toBe("?");
  });
});

describe("actionName", () => {
  it("names the WhatsApp actions for what they do", () => {
    expect(actionName("whatsapp.template_submit")).toBe("Submit a WhatsApp template for Meta's review");
    expect(actionName("whatsapp.approval_digest")).toBe("Send the list of approvals waiting on WhatsApp");
  });
});
