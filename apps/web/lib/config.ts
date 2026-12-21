import "server-only";

import { parseSignInProviders, type SignInProvider } from "./sign-in-providers";

/**
 * Server-side configuration. Nothing here is sent to the browser: the access token stays
 * in an encrypted, httpOnly cookie and API calls are made from the server.
 */
export interface WebConfig {
  environment: "local" | "ci" | "staging" | "production";
  apiUrl: string;
  webUrl: string;
  sessionSecret: string;
  oidc: {
    issuer: string;
    clientId: string;
    clientSecret: string | undefined;
    scopes: string;
    audience: string | undefined;
    /** Sent as `acr_values` when signing in again for MFA step-up (provider-specific). */
    stepUpAcrValues: string | undefined;
    /** The platform admin API's audience, requested when an operator signs in (1.7.1). */
    adminAudience: string | undefined;
    /**
     * The admin sign-in's own OAuth client (1.7.3). Providers that give every client the same
     * audience (WorkOS AuthKit) tell the admin sign-in apart by it instead of the audience.
     */
    adminClientId: string | undefined;
  } | null;
  devAuthSecret: string | undefined;
  /**
   * The app's own sign-in screens on the WorkOS API (owner, 2026-12-20), instead of the hosted
   * sign-in page. Null: the hosted page (MOS_SIGN_IN_MODE=hosted, the default).
   */
  ownSignIn: { apiUrl: string; apiKey: string; clientId: string } | null;
  /**
   * Who asks for the second step: "provider" (WorkOS's own two-step) or "own" (the app's,
   * with an authenticator app, text or WhatsApp code; the API's MOS_SECOND_STEP must match).
   */
  secondStep: "provider" | "own";
  /** Sign in with Google, Apple or Microsoft: the buttons shown (switched on at the provider). */
  signInProviders: SignInProvider[];
  /** How long an operator's sign-in lasts; the admin API refuses older second factors. */
  adminSessionSeconds: number;
}

const ENVIRONMENTS = ["local", "ci", "staging", "production"] as const;

export function readConfig(env: Record<string, string | undefined> = process.env): WebConfig {
  const environment = (env.MOS_ENVIRONMENT ?? "local") as WebConfig["environment"];
  if (!ENVIRONMENTS.includes(environment)) {
    throw new Error(`MOS_ENVIRONMENT must be one of ${ENVIRONMENTS.join(", ")}`);
  }
  const sessionSecret = env.MOS_SESSION_SECRET ?? "";
  if (sessionSecret.length < 32) {
    throw new Error("MOS_SESSION_SECRET must be at least 32 characters");
  }
  const devAuthSecret = env.MOS_AUTH_DEV_SECRET || undefined;
  const hosted = environment === "staging" || environment === "production";
  if (devAuthSecret && hosted) {
    throw new Error("MOS_AUTH_DEV_SECRET is only allowed in local and CI");
  }
  const issuer = env.MOS_OIDC_ISSUER;
  const clientId = env.MOS_OIDC_CLIENT_ID;
  if (hosted && (!issuer || !clientId)) {
    throw new Error("MOS_OIDC_ISSUER and MOS_OIDC_CLIENT_ID are required in staging/production");
  }
  return {
    environment,
    apiUrl: (env.MOS_API_URL ?? "http://localhost:8000").replace(/\/$/, ""),
    webUrl: (env.MOS_WEB_URL ?? "http://localhost:3000").replace(/\/$/, ""),
    sessionSecret,
    oidc:
      issuer && clientId
        ? {
            issuer,
            clientId,
            clientSecret: env.MOS_OIDC_CLIENT_SECRET || undefined,
            scopes: env.MOS_OIDC_SCOPES ?? "openid profile email offline_access",
            audience: env.MOS_OIDC_AUDIENCE || undefined,
            stepUpAcrValues: env.MOS_OIDC_STEP_UP_ACR_VALUES || undefined,
            adminAudience: env.MOS_OIDC_ADMIN_AUDIENCE || undefined,
            adminClientId: env.MOS_OIDC_ADMIN_CLIENT_ID || undefined,
          }
        : null,
    devAuthSecret,
    ownSignIn: ownSignIn(env, hosted),
    secondStep: secondStep(env),
    signInProviders: parseSignInProviders(env.MOS_SIGN_IN_PROVIDERS),
    adminSessionSeconds: adminSessionSeconds(env.MOS_ADMIN_SESSION_MAX_AGE_SECONDS),
  };
}

function ownSignIn(env: Record<string, string | undefined>, hosted: boolean): WebConfig["ownSignIn"] {
  const mode = env.MOS_SIGN_IN_MODE ?? "hosted";
  if (mode !== "hosted" && mode !== "own") throw new Error("MOS_SIGN_IN_MODE must be hosted or own");
  if (mode === "hosted") return null;
  const apiKey = env.MOS_WORKOS_API_KEY ?? "";
  const clientId = env.MOS_WORKOS_CLIENT_ID ?? "";
  const apiUrl = (env.MOS_WORKOS_API_URL ?? "https://api.workos.com").replace(/\/$/, "");
  if (!apiKey || !clientId.startsWith("client_")) {
    throw new Error("MOS_SIGN_IN_MODE=own needs MOS_WORKOS_API_KEY and MOS_WORKOS_CLIENT_ID (client_...)");
  }
  if (hosted && !apiUrl.startsWith("https://")) throw new Error("MOS_WORKOS_API_URL must use https");
  return { apiUrl, apiKey, clientId };
}

function secondStep(env: Record<string, string | undefined>): WebConfig["secondStep"] {
  const value = env.MOS_SECOND_STEP ?? "provider";
  if (value !== "provider" && value !== "own") throw new Error("MOS_SECOND_STEP must be provider or own");
  if (value === "own" && env.MOS_SIGN_IN_MODE !== "own") {
    throw new Error("MOS_SECOND_STEP=own needs the own sign-in screens (MOS_SIGN_IN_MODE=own)");
  }
  return value;
}

/** Same bounds and default as the API's `MOS_ADMIN_SESSION_MAX_AGE_SECONDS`. */
function adminSessionSeconds(value: string | undefined): number {
  if (value === undefined || value === "") return 3600;
  const seconds = Number(value);
  if (!Number.isInteger(seconds) || seconds < 60 || seconds > 43_200) {
    throw new Error("MOS_ADMIN_SESSION_MAX_AGE_SECONDS must be a whole number from 60 to 43200");
  }
  return seconds;
}

let cached: WebConfig | undefined;

export function config(): WebConfig {
  cached ??= readConfig();
  return cached;
}
