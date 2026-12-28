import "server-only";

import { createPublicApiClient, type Schemas } from "@mos/api-client";

import { config } from "./config";
import { isPayToken } from "./payment-links";

/**
 * The two public addresses of tracked links (backlog P.1.5): a link that counts a click and
 * sends the visitor on, and the brand's link page. Visitors have no account here: the signed
 * token in the address is all the API needs, and it grants nothing else.
 */
export type LinkPage = Schemas["PublicBioOut"];

/**
 * Counts one click and says where to send the visitor; null when the link is not ours or is
 * archived. `count: false` (not a person's click: see `notAClick`) counts nothing.
 */
export async function followLink(token: string, count = true): Promise<string | null> {
  if (!isPayToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).POST("/api/v1/pay/go/{token}", {
    params: { path: { token }, query: { count } },
    cache: "no-store",
  });
  if (result.data) return result.data.url;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The link could not be followed (${result.response.status})`);
}

export type ShortAddress = Schemas["ShortOut"];

const SHORT_CODE = /^[A-Za-z0-9]{8}$/;

/**
 * What a short address stands for; null when the code is not ours or its link is archived.
 * For a tracked link this counts one click (unless `count` is false).
 */
export async function followShortAddress(code: string, count = true): Promise<ShortAddress | null> {
  if (!SHORT_CODE.test(code)) return null;
  const result = await createPublicApiClient(config().apiUrl).POST("/api/v1/pay/short/{code}", {
    params: { path: { code }, query: { count } },
    cache: "no-store",
  });
  if (result.data) return result.data;
  // 429: too many unknown codes in a row (someone guessing); this one is not known either.
  if ([404, 422, 429].includes(result.response.status)) return null;
  throw new Error(`The short address could not be followed (${result.response.status})`);
}

/** What the brand's link page shows; null when the address is not ours. Changes nothing. */
export async function readLinkPage(token: string): Promise<LinkPage | null> {
  if (!isPayToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).GET("/api/v1/pay/links/{token}", {
    params: { path: { token } },
    cache: "no-store",
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The link page could not be read (${result.response.status})`);
}

export type PraiseWall = Schemas["PublicPraiseWallOut"];

/** What a brand's wall of love shows (backlog RM.2), or null for a wall that is not ours. */
export async function readPraiseWall(token: string): Promise<PraiseWall | null> {
  if (!isPayToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).GET("/api/v1/pay/love/{token}", {
    params: { path: { token } },
    cache: "no-store",
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The wall could not be read (${result.response.status})`);
}
