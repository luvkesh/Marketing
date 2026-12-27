import "server-only";

import { createPublicApiClient, type Schemas } from "@mos/api-client";

import { config } from "./config";

/**
 * Unsubscribe links in campaign email (backlog 6.5.4). The people who use them have no
 * account here: the signed token in the link is all the API needs, and grants nothing but
 * reading whose address it is, unsubscribing it and taking that back.
 */
export type UnsubscribeState = Schemas["UnsubscribeOut"];

/**
 * Who the stop covers, as the page names it: the suppression is the organization's, so
 * "T4 Travel (Main)", or one name when they match. Empty when neither is known.
 */
export function senderName(found: { brand: string; organization?: string }): string {
  const brand = found.brand.trim();
  const org = (found.organization ?? "").trim();
  if (!org || org === brand) return brand;
  return brand ? `${org} (${brand})` : org;
}

/**
 * What the page shows for a link it could read (t3-7, t3-8, t3-9): a test copy's link
 * changes nothing; an address stopped by the person's own unsubscribe can come back, one
 * stopped by a bounce, a complaint or the business's do-not-contact list cannot; and "You
 * are subscribed again" shows only right after that press in this browser (`justRejoined`,
 * a short-lived cookie the press sets), not for anyone who opens the address later.
 */
export type PageView = "test" | "ask" | "welcome_back" | "done" | "done_final";

export function pageView(found: Pick<UnsubscribeState, "unsubscribed" | "can_rejoin" | "test">, justRejoined: boolean): PageView {
  if (found.test) return "test";
  if (found.unsubscribed) return found.can_rejoin ? "done" : "done_final";
  return justRejoined ? "welcome_back" : "ask";
}

/** The cookie the "Subscribe me again" press sets, for this link's page only, briefly. */
export const REJOINED_COOKIE = "mos_rejoined";
export const REJOINED_MAX_AGE = 60;

/** The shape the API signs; anything else is not one of our links. */
const TOKEN = /^[A-Za-z0-9_-]{10,100}$/;

export function isToken(value: string): boolean {
  return TOKEN.test(value);
}

/** Whose address the link is for; null when the link is not ours. Changes nothing. */
export async function readLink(token: string): Promise<UnsubscribeState | null> {
  if (!isToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).GET("/api/v1/unsubscribe/{token}", {
    params: { path: { token } },
    cache: "no-store",
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The unsubscribe link could not be read (${result.response.status})`);
}

/** Unsubscribes the link's address; null when the link is not ours. Again is harmless. */
export async function unsubscribeByLink(token: string, oneClick: boolean): Promise<UnsubscribeState | null> {
  if (!isToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).POST("/api/v1/unsubscribe/{token}", {
    params: { path: { token } },
    body: { one_click: oneClick },
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The unsubscribe link could not be used (${result.response.status})`);
}

/**
 * Whether a one-click POST says `List-Unsubscribe=One-Click`, as RFC 8058 requires of mail
 * clients (form-encoded, or the same pair in a multipart form). A link scanner that POSTs
 * an empty body does not unsubscribe anyone.
 */
export async function asksOneClick(request: Request): Promise<boolean> {
  try {
    const type = request.headers.get("content-type") ?? "";
    if (type.includes("multipart/form-data")) return (await request.formData()).get("List-Unsubscribe") === "One-Click";
    return new URLSearchParams((await request.text()).trim()).get("List-Unsubscribe") === "One-Click";
  } catch {
    return false;
  }
}

/**
 * Takes the link's unsubscribe back ("Subscribe me again"); null when the link is not ours.
 * A bounce, a spam complaint or an address a person put on the do-not-contact list stays
 * unsubscribed: the answer's `unsubscribed` says so.
 */
export async function resubscribeByLink(token: string): Promise<UnsubscribeState | null> {
  if (!isToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).POST("/api/v1/unsubscribe/{token}/resubscribe", {
    params: { path: { token } },
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The link could not be used to subscribe again (${result.response.status})`);
}
