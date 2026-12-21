import { describe, expect, it } from "vitest";

import { readConfig } from "@/lib/config";

const base = { MOS_SESSION_SECRET: "s".repeat(32) };

describe("readConfig", () => {
  it("applies local defaults and trims trailing slashes", () => {
    const cfg = readConfig({ ...base, MOS_API_URL: "http://api:8000/" });
    expect(cfg.environment).toBe("local");
    expect(cfg.apiUrl).toBe("http://api:8000");
    expect(cfg.oidc).toBeNull();
  });

  it("reads the sign-in providers to show, in a fixed order, and refuses unknown ones", () => {
    expect(readConfig(base).signInProviders).toEqual([]);
    expect(readConfig({ ...base, MOS_SIGN_IN_PROVIDERS: " Microsoft,google " }).signInProviders).toEqual([
      "google",
      "microsoft",
    ]);
    expect(() => readConfig({ ...base, MOS_SIGN_IN_PROVIDERS: "google,facebook" })).toThrow(/unknown provider/);
  });

  it("switches the own sign-in screens on only with a WorkOS key and client", () => {
    expect(readConfig(base).ownSignIn).toBeNull();
    expect(() => readConfig({ ...base, MOS_SIGN_IN_MODE: "mine" })).toThrow(/hosted or own/);
    expect(() => readConfig({ ...base, MOS_SIGN_IN_MODE: "own" })).toThrow(/MOS_WORKOS_API_KEY/);
    expect(
      readConfig({ ...base, MOS_SIGN_IN_MODE: "own", MOS_WORKOS_API_KEY: "sk_1", MOS_WORKOS_CLIENT_ID: "client_1" }).ownSignIn,
    ).toEqual({ apiUrl: "https://api.workos.com", apiKey: "sk_1", clientId: "client_1" });
  });

  it("asks for the app's own second step only on the own sign-in screens", () => {
    expect(readConfig(base).secondStep).toBe("provider");
    expect(() => readConfig({ ...base, MOS_SECOND_STEP: "own" })).toThrow(/MOS_SIGN_IN_MODE=own/);
    const own = { ...base, MOS_SIGN_IN_MODE: "own", MOS_WORKOS_API_KEY: "sk_1", MOS_WORKOS_CLIENT_ID: "client_1" };
    expect(readConfig({ ...own, MOS_SECOND_STEP: "own" }).secondStep).toBe("own");
    expect(() => readConfig({ ...own, MOS_SECOND_STEP: "sms" })).toThrow(/provider or own/);
  });

  it("requires a long session secret", () => {
    expect(() => readConfig({ MOS_SESSION_SECRET: "short" })).toThrow(/at least 32/);
  });

  it("refuses the dev secret and missing OIDC outside local/CI", () => {
    const prod = { ...base, MOS_ENVIRONMENT: "production" };
    expect(() =>
      readConfig({ ...prod, MOS_AUTH_DEV_SECRET: "dev", MOS_OIDC_ISSUER: "https://i", MOS_OIDC_CLIENT_ID: "c" }),
    ).toThrow(/only allowed in local/);
    expect(() => readConfig(prod)).toThrow(/required in staging\/production/);
    const ok = readConfig({ ...prod, MOS_OIDC_ISSUER: "https://idp.example", MOS_OIDC_CLIENT_ID: "web" });
    expect(ok.oidc?.scopes).toContain("openid");
  });

  it("reads the platform admin settings", () => {
    expect(readConfig(base).adminSessionSeconds).toBe(3600);
    expect(readConfig({ ...base, MOS_ADMIN_SESSION_MAX_AGE_SECONDS: "900" }).adminSessionSeconds).toBe(900);
    for (const bad of ["30", "50000", "1.5", "soon"]) {
      expect(() => readConfig({ ...base, MOS_ADMIN_SESSION_MAX_AGE_SECONDS: bad })).toThrow(/60 to 43200/);
    }
    const oidc = { ...base, MOS_OIDC_ISSUER: "https://idp.example", MOS_OIDC_CLIENT_ID: "web" };
    expect(readConfig(oidc).oidc?.adminAudience).toBeUndefined();
    expect(readConfig({ ...oidc, MOS_OIDC_ADMIN_AUDIENCE: "mos-admin" }).oidc?.adminAudience).toBe("mos-admin");
    // WorkOS: the admin sign-in is its own client, with the same audience as the product.
    expect(readConfig(oidc).oidc?.adminClientId).toBeUndefined();
    expect(readConfig({ ...oidc, MOS_OIDC_ADMIN_CLIENT_ID: "admin" }).oidc?.adminClientId).toBe("admin");
  });

  it("rejects unknown environments", () => {
    expect(() => readConfig({ ...base, MOS_ENVIRONMENT: "prod" })).toThrow(/MOS_ENVIRONMENT/);
  });
});
