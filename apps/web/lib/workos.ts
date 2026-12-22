import "server-only";

import { config } from "./config";
import type { Session } from "./session";
import { sessionFrom } from "./session-refresh";

/**
 * The WorkOS API behind the app's own sign-in screens (owner, 2026-12-20: "use the WorkOS API
 * with custom UI"). WorkOS keeps the passwords, sends the emails, checks two-step codes and
 * runs bot protection; these screens only collect what people type. Read 2026-12-20:
 * workos.com/docs/reference/authkit/authentication (authenticate and its grants),
 * /authentication-errors, /mfa (enrol a factor), /reference/mfa/challenge/create,
 * /magic-auth, /password-reset, /user/create, /authentication/get-authorization-url.
 */

export type Pending =
  | { kind: "verify_email"; token: string; email: string }
  | { kind: "enrol"; token: string; userId: string; email: string }
  | { kind: "challenge"; token: string; factorId: string; email: string };

export type Outcome =
  | { ok: true; session: Session }
  | { ok: false; pending: Pending }
  | { ok: false; error: string; code: string };

interface Problem {
  code?: string;
  error?: string;
  message?: string;
  pending_authentication_token?: string;
  email?: string;
  user?: { id?: string; email?: string };
  authentication_factors?: { id?: string; type?: string }[];
}

export class WorkOSUnavailable extends Error {}

function own() {
  const found = config().ownSignIn;
  if (!found) throw new Error("the own sign-in screens are not switched on");
  return found;
}

async function call(path: string, init: { method?: string; body?: unknown } = {}): Promise<{ status: number; body: unknown }> {
  const { apiUrl, apiKey } = own();
  let response: Response;
  try {
    response = await fetch(`${apiUrl}${path}`, {
      method: init.method ?? "POST",
      headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
  } catch {
    throw new WorkOSUnavailable("WorkOS could not be reached");
  }
  if (response.status >= 500) throw new WorkOSUnavailable(`WorkOS answered ${response.status}`);
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  return { status: response.status, body };
}

/** The person's browser, for WorkOS's bot protection (Radar). */
export interface Visitor {
  ipAddress?: string;
  userAgent?: string;
}

async function finishing(path: string, grant: Record<string, string>, visitor: Visitor): Promise<Outcome> {
  const { clientId, apiKey } = own();
  const { status, body } = await call(path, {
    body: {
      client_id: clientId,
      client_secret: apiKey,
      ...grant,
      ...(visitor.ipAddress ? { ip_address: visitor.ipAddress } : {}),
      ...(visitor.userAgent ? { user_agent: visitor.userAgent } : {}),
    },
  });
  if (status < 300) {
    const session = sessionFrom(body);
    if (session) return { ok: true, session };
    return { ok: false, code: "bad_tokens", error: "Sign-in didn't finish. Please try again." };
  }
  return pendingOrError(body);
}

function pendingOrError(body: unknown): Outcome {
  const p = (body ?? {}) as Problem;
  const code = p.code ?? p.error ?? "unknown";
  const token = p.pending_authentication_token;
  const email = p.user?.email ?? p.email ?? "";
  if (code === "email_verification_required" && token) {
    return { ok: false, pending: { kind: "verify_email", token, email } };
  }
  if (code === "mfa_enrollment" && token && p.user?.id) {
    return { ok: false, pending: { kind: "enrol", token, userId: p.user.id, email } };
  }
  if (code === "mfa_challenge" && token) {
    const factor = (p.authentication_factors ?? []).find((f) => f.type === "totp" && f.id);
    if (factor?.id) return { ok: false, pending: { kind: "challenge", token, factorId: factor.id, email } };
  }
  return { ok: false, code, error: message(code) };
}

function message(code: string): string {
  switch (code) {
    case "invalid_credentials":
      // WorkOS says the same for an address with no account, so this names both ways on.
      return "That email and password don't match. Try again or email yourself a code. New here? Create an account below.";
    case "invalid_one_time_code":
    case "mfa_verification_failed":
      return "That code isn't right, or it has run out. Check it and try again.";
    case "sso_required":
    case "organization_authentication_methods_required":
      return "Your company signs you in. Go back and choose “Sign in with your company (SSO)”.";
    case "organization_selection_required":
      return "This account belongs to more than one company. Go back and choose “Sign in with your company (SSO)”.";
    case "radar_challenge":
    case "radar_sign_up_challenge":
      return "We need to be sure it's you. Please use a code sent to your email.";
    default:
      return "Sign-in didn't work. Please try again in a minute.";
  }
}

const GRANT = {
  magic: "urn:workos:oauth:grant-type:magic-auth:code",
  verify: "urn:workos:oauth:grant-type:email-verification:code",
  totp: "urn:workos:oauth:grant-type:mfa-totp",
} as const;

export const signInWithPassword = (email: string, password: string, visitor: Visitor) =>
  finishing("/user_management/authenticate", { grant_type: "password", email, password }, visitor);

export const signInWithCode = (email: string, code: string, visitor: Visitor) =>
  finishing("/user_management/authenticate", { grant_type: GRANT.magic, email, code }, visitor);

export const verifyEmail = (pendingToken: string, code: string, visitor: Visitor) =>
  finishing(
    "/user_management/authenticate",
    { grant_type: GRANT.verify, pending_authentication_token: pendingToken, code },
    visitor,
  );

export const finishTwoStep = (pendingToken: string, challengeId: string, code: string, visitor: Visitor) =>
  finishing(
    "/user_management/authenticate",
    {
      grant_type: GRANT.totp,
      pending_authentication_token: pendingToken,
      authentication_challenge_id: challengeId,
      code,
    },
    visitor,
  );

export const signInWithProviderCode = (code: string, codeVerifier: string, visitor: Visitor) =>
  finishing("/user_management/authenticate", { grant_type: "authorization_code", code, code_verifier: codeVerifier }, visitor);

/** Emails a six-digit sign-in code (a new address gets an account when it is used). */
export async function sendCode(email: string): Promise<boolean> {
  const { status } = await call("/user_management/magic_auth", { body: { email } });
  return status < 300;
}

/**
 * A new account with a password. "exists" only when WorkOS refuses the details (an address
 * that already has an account); a rate limit or an outage is "failed", not "you already
 * have an account".
 */
export async function createAccount(email: string, password: string): Promise<"created" | "exists" | "weak" | "failed"> {
  const { status, body } = await call("/user_management/users", { body: { email, password } });
  if (status < 300) return "created";
  if (status !== 400 && status !== 409 && status !== 422) return "failed";
  const text = JSON.stringify(body ?? "").toLowerCase();
  if (text.includes("password")) return "weak";
  return "exists";
}

/** Sets up an authenticator app: the QR code to scan, its secret, and the challenge to answer. */
export async function enrolApp(userId: string): Promise<{ qr: string; secret: string; challengeId: string } | null> {
  const { status, body } = await call(`/user_management/users/${encodeURIComponent(userId)}/auth_factors`, {
    body: { type: "totp", totp_issuer: "AutoGrow X" },
  });
  const b = body as {
    authentication_factor?: { totp?: { qr_code?: string; secret?: string } };
    authentication_challenge?: { id?: string };
  } | null;
  const qr = b?.authentication_factor?.totp?.qr_code;
  const secret = b?.authentication_factor?.totp?.secret;
  const challengeId = b?.authentication_challenge?.id;
  if (status >= 300 || !qr || !secret || !challengeId || !qr.startsWith("data:image/")) return null;
  return { qr, secret, challengeId };
}

export async function challengeApp(factorId: string): Promise<string | null> {
  const { status, body } = await call(`/auth/factors/${encodeURIComponent(factorId)}/challenge`, { body: {} });
  const id = (body as { id?: string } | null)?.id;
  return status < 300 && id ? id : null;
}

/** Emails a link to choose a new password. Always "sent", so nobody learns who has an account. */
export async function sendPasswordReset(email: string): Promise<void> {
  await call("/user_management/password_reset", { body: { email } });
}

export async function resetPassword(token: string, password: string): Promise<"done" | "invalid" | "weak"> {
  const { status, body } = await call("/user_management/password_reset/confirm", {
    body: { token, new_password: password },
  });
  if (status < 300) return "done";
  return JSON.stringify(body ?? "").toLowerCase().includes("password_strength") ? "weak" : "invalid";
}

/** Where to send someone to sign in with Google, Apple, Microsoft or their company. */
export function providerUrl(
  target: { provider: string } | { organizationId: string },
  state: string,
  codeChallenge: string,
): string {
  const { apiUrl, clientId } = own();
  const params = new URLSearchParams({
    client_id: clientId,
    redirect_uri: `${config().webUrl}/auth/callback`,
    response_type: "code",
    state,
    code_challenge: codeChallenge,
    code_challenge_method: "S256",
    ...("provider" in target ? { provider: target.provider } : { organization_id: target.organizationId }),
  });
  return `${apiUrl}/user_management/authorize?${params.toString()}`;
}

export function logoutUrl(sessionId: string): string {
  const { apiUrl } = own();
  const params = new URLSearchParams({ session_id: sessionId, return_to: `${config().webUrl}/` });
  return `${apiUrl}/user_management/sessions/logout?${params.toString()}`;
}
