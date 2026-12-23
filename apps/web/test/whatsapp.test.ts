import { describe, expect, it } from "vitest";

import {
  broadcastLabel,
  nameOf,
  previewOf,
  shortName,
  sourceLine,
  templateAccounts,
  templateReason,
  templateStatus,
} from "@/lib/whatsapp";

describe("whatsapp templates", () => {
  it("makes a template name Meta takes from a title", () => {
    expect(nameOf("Monsoon fares: Goa’s hills, 2,499!")).toBe("monsoon_fares_goa_s_hills_2_499");
    expect(nameOf("Café Déjà vu")).toBe("cafe_deja_vu");
    expect(nameOf("  ---  ")).toBe("");
  });

  it("shows what a recipient sees from the components", () => {
    const preview = previewOf([
      { type: "HEADER", format: "TEXT", text: "Monsoon fares" },
      { type: "BODY", text: "Five hill stations." },
      { type: "FOOTER", text: "Reply STOP to stop" },
      { type: "BUTTONS", buttons: [{ type: "QUICK_REPLY", text: "Show me" }, { type: "QUICK_REPLY", text: "Not now" }] },
    ]);
    expect(preview).toEqual({
      header: "Monsoon fares",
      body: "Five hill stations.",
      footer: "Reply STOP to stop",
      buttons: ["Show me", "Not now"],
    });
    expect(previewOf([{ type: "HEADER", format: "IMAGE" }, { type: "BODY", text: "Hi" }]).header).toBe("(image header)");
  });

  it("names statuses, sources, broadcasts and the accounts that take templates", () => {
    expect(templateStatus("approved")).toEqual({ label: "Approved by Meta", tone: "success" });
    expect(templateStatus("something_new").label).toBe("something_new");
    expect(sourceLine({ adaptation_id: null })).toBe("Made in WhatsApp Manager");
    expect(sourceLine({ adaptation_id: "a" })).toBe("Made from approved content");
    expect(broadcastLabel({ version: 2, copy: { text: "x".repeat(80) } })).toBe(`${"x".repeat(59)}… (v2)`);
    expect(broadcastLabel({ version: 1, copy: { header: "Fares", text: "Body" } })).toBe("Fares (v1)");
    const accounts = [
      { id: "1", channel: "whatsapp", status: "connected" },
      { id: "2", channel: "whatsapp", status: "expired" },
      { id: "3", channel: "email", status: "connected" },
    ];
    expect(templateAccounts(accounts).map((a) => a.id)).toEqual(["1"]);
  });

  it("says why Meta rejected a template in plain words, with what to do next", () => {
    expect(templateReason({ status: "rejected", reason: "INVALID_FORMAT" })).toMatch(
      /^Meta found a formatting problem in it .* Fix the text and submit it again under a new name\.$/,
    );
    expect(templateReason({ status: "rejected", reason: "SOMETHING_NEW" })).toBe(
      "Meta rejected it (something new). Fix the text and submit it again under a new name.",
    );
    expect(templateReason({ status: "failed", reason: "No budget." })).toBe("No budget.");
    expect(templateReason({ status: "deleted", reason: "INVALID_FORMAT" })).toBeNull();
    expect(templateReason({ status: "approved", reason: null })).toBeNull();
  });

  it("shortens a long template name for headings and pickers", () => {
    expect(shortName("monsoon_fares")).toBe("monsoon_fares");
    const long = "a".repeat(512);
    expect(shortName(long)).toHaveLength(60);
    expect(shortName(long).endsWith("…")).toBe(true);
  });
});
