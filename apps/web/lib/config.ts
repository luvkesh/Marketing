import "server-only";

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
  } | null;
  devAuthSecret: string | undefined;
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
          }
        : null,
    devAuthSecret,
  };
}

let cached: WebConfig | undefined;

export function config(): WebConfig {
  cached ??= readConfig();
  return cached;
}
