import { EncryptJWT, jwtDecrypt } from "jose";

/**
 * Sealed cookies: A256GCM-encrypted JWTs keyed from MOS_SESSION_SECRET. Tampered,
 * expired or foreign cookies decrypt to null.
 */
export interface Session {
  accessToken: string;
  /** Epoch seconds. */
  expiresAt: number;
  email: string;
  idToken?: string;
}

export interface LoginTransaction {
  state: string;
  nonce: string;
  codeVerifier: string;
  returnTo: string;
}

export const SESSION_COOKIE = "mos_session";
export const LOGIN_COOKIE = "mos_login";

async function key(secret: string, purpose: string): Promise<Uint8Array> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(`${purpose}:${secret}`),
  );
  return new Uint8Array(digest);
}

export async function seal<T extends object>(
  value: T,
  secret: string,
  purpose: string,
  expiresAt: number,
): Promise<string> {
  return new EncryptJWT({ v: value })
    .setProtectedHeader({ alg: "dir", enc: "A256GCM" })
    .setIssuedAt()
    .setExpirationTime(expiresAt)
    .setAudience(purpose)
    .encrypt(await key(secret, purpose));
}

export async function unseal<T>(
  token: string | undefined,
  secret: string,
  purpose: string,
): Promise<T | null> {
  if (!token) return null;
  try {
    const { payload } = await jwtDecrypt(token, await key(secret, purpose), { audience: purpose });
    return (payload.v as T) ?? null;
  } catch {
    return null;
  }
}

/** Only same-site relative paths, so a crafted returnTo cannot redirect off-site. */
export function safeReturnTo(value: string | null | undefined): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) {
    return "/o";
  }
  return value;
}
