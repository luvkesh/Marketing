import { describe, expect, it } from "vitest";

import { readConfig } from "@/lib/config";
import { problemState } from "@/lib/form";
import { minorToDecimal } from "@/lib/money";
import { DEV_CODE, parseMaxAge, stepUpHref, stepUpMaxAge, stepUpMessage, withKept } from "@/lib/step-up";

const challenge = (detail: unknown) => ({
  type: "about:blank",
  status: 401,
  code: "insufficient_user_authentication",
  title: "confirm it's you",
  detail,
});

describe("MFA step-up", () => {
  it("turns the API's challenge into a prompt to confirm, keeping its max_age", () => {
    expect(problemState(challenge({ action: "model.quota_raise", max_age: 120, acr_values: [] }))).toEqual({
      error: "Confirm it's you with your sign-in code, then try again. Nothing was changed.",
      stepUp: { maxAge: 120 },
    });
    expect(problemState(challenge(null)).stepUp).toEqual({ maxAge: 300 });
    expect(stepUpMaxAge({ max_age: -1 })).toBe(300);
    expect(problemState({ type: "about:blank", status: 403, code: "forbidden", title: "no" }).stepUp).toBeUndefined();
  });

  it("names the button to press again after the sign-in code", () => {
    expect(stepUpMessage("Stop everything")).toBe(
      "Confirm it's you with your sign-in code, then press “Stop everything” again. Nothing was changed.",
    );
  });

  it("keeps what was typed in the chosen fields for the way back", () => {
    const form = new FormData();
    form.set("reason", "Wrong prices going out");
    form.set("secret", "not kept");
    expect(withKept("/o/a/stop", form, ["reason"])).toBe("/o/a/stop?reason=Wrong+prices+going+out");
    expect(withKept("/o/a/stop?reason=old", new FormData(), ["reason"])).toBe("/o/a/stop");
    expect(withKept("/o/a/stop", form, [])).toBe("/o/a/stop");
    expect(withKept("/o/a/stop", null, ["reason"])).toBe("/o/a/stop");
    form.set("reason", "x".repeat(501));
    expect(withKept("/o/a/stop", form, ["reason"])).toBe("/o/a/stop");
  });

  it("signs in again and comes back to the same page", () => {
    expect(stepUpHref("/o/a/b/b/costs", 300)).toBe("/auth/login?step_up=1&max_age=300&returnTo=%2Fo%2Fa%2Fb%2Fb%2Fcosts");
  });

  it("reads max_age as whole seconds, at most an hour", () => {
    expect([parseMaxAge("300"), parseMaxAge("0"), parseMaxAge("9999"), parseMaxAge("-5"), parseMaxAge("1e3"), parseMaxAge(null)]).toEqual([
      300, 0, 3600, 0, 0, 0,
    ]);
  });

  it("accepts six digits as the local stand-in for an authenticator code", () => {
    expect(DEV_CODE.test("123456")).toBe(true);
    expect(DEV_CODE.test("12345")).toBe(false);
    expect(DEV_CODE.test("12345a")).toBe(false);
  });

  it("passes the provider's acr values through configuration", () => {
    const cfg = readConfig({
      MOS_SESSION_SECRET: "s".repeat(32),
      MOS_OIDC_ISSUER: "https://idp.example",
      MOS_OIDC_CLIENT_ID: "web",
      MOS_OIDC_STEP_UP_ACR_VALUES: "http://schemas.openid.net/pape/policies/2007/06/multi-factor",
    });
    expect(cfg.oidc?.stepUpAcrValues).toBe("http://schemas.openid.net/pape/policies/2007/06/multi-factor");
  });

  it("shows limits as exact amounts in form fields", () => {
    expect([minorToDecimal(2500, "USD"), minorToDecimal(5, "USD"), minorToDecimal(100000, "USD"), minorToDecimal(7, "JPY")]).toEqual([
      "25.00",
      "0.05",
      "1000.00",
      "7",
    ]);
  });
});
