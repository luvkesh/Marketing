import "server-only";

import { createPublicApiClient, type Schemas } from "@mos/api-client";
import { cache } from "react";

import { config } from "./config";
import { isPayToken } from "./payment-links";

/**
 * The public page of a tracked payment link (backlog P.1.3). The people who open it have no
 * account here: the signed token in the address is all the API needs, and it grants nothing
 * but reading what the page shows and counting the open.
 */
export type PayPage = Schemas["PublicLinkOut"];

/** What the page shows; null when the link is not ours. Changes nothing. Read once per
 * request: the page's head and body both need it. */
export const readPayPage = cache(async function readPayPage(token: string): Promise<PayPage | null> {
  if (!isPayToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).GET("/api/v1/pay/{token}", {
    params: { path: { token } },
    cache: "no-store",
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The payment link could not be read (${result.response.status})`);
});

/** The page's UPI QR code as SVG text; null when the link is not ours or is archived. */
export async function readPayQr(token: string): Promise<string | null> {
  if (!isPayToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).GET("/api/v1/pay/{token}/qr", {
    params: { path: { token } },
    parseAs: "text",
    cache: "no-store",
  });
  return result.response.ok && typeof result.data === "string" ? result.data : null;
}

/** Counts one open of the page. Never throws: a count must not break paying. */
export async function countPayPageOpen(token: string): Promise<void> {
  if (!isPayToken(token)) return;
  try {
    await createPublicApiClient(config().apiUrl).POST("/api/v1/pay/{token}/opened", { params: { path: { token } } });
  } catch {
    // Not counted this time.
  }
}
