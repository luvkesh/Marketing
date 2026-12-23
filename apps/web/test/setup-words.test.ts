import { describe, expect, it } from "vitest";

import { plainReason, problemState } from "@/lib/form";
import { fieldsInvalidMessage } from "@/lib/integrations";
import { sameName } from "@/lib/names";

describe("setup's words for a refusal", () => {
  it("names an ad account field as the form does", () => {
    const state = problemState({
      title: "request validation failed",
      status: 422,
      code: "validation_failed",
      detail: [{ loc: ["body", "account_ref"], msg: "Value error, a Google Ads ID has 10 digits", type: "value_error" }],
    });
    expect(state.details?.[0]).toMatch(/^Ad account ID: /);
  });

  it("names it so when the reason arrives as plain text (T2-10)", () => {
    const state = problemState({
      title: "request validation failed",
      status: 422,
      code: "validation_failed",
      detail: "Value error, account_ref: a Google Ads ID has 10 digits, like 123-456-7890",
    });
    expect(state.details?.[0]).toBe("Ad account ID: a Google Ads ID has 10 digits, like 123-456-7890.");
    expect(plainReason("manager_ref: a Google Ads ID has 10 digits")).toMatch(/^Manager account ID: /);
    expect(plainReason("timeframe_end must be after timeframe_start")).toBe("Timeframe end must be after timeframe start.");
  });

  it("names a token form's fields mid-sentence, one or several", () => {
    expect(fieldsInvalidMessage(["Your Bluesky handle", "App password"], "Bluesky")).toBe(
      "Check your Bluesky handle and app password: they do not look like what Bluesky shows. Copy them again from Bluesky's settings.",
    );
    expect(fieldsInvalidMessage(["API token"], "Telegram")).toBe(
      "Check API token: it does not look like what Telegram shows. Copy it again from Telegram's settings.",
    );
  });

  it("tells a business name already used, ignoring case and spaces", () => {
    expect(sameName("T2B  co ", ["T2B Co"])).toBe(true);
    expect(sameName("T2B Co Two", ["T2B Co"])).toBe(false);
  });
});
