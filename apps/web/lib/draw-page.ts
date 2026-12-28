import "server-only";

import { createPublicApiClient } from "@mos/api-client";
import { cache } from "react";

import { config } from "./config";
import type { DrawRecord } from "./giveaways";
import { isPayToken } from "./payment-links";

/**
 * A giveaway's public record (Lucky Draw). Its readers have no account here: the signed token
 * in the address names the giveaway and lets them read its rules and result, nothing else.
 */
export const readDraw = cache(async function readDraw(token: string): Promise<DrawRecord | null> {
  if (!isPayToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).GET("/api/v1/pay/draw/{token}", {
    params: { path: { token } },
    cache: "no-store",
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The record could not be read (${result.response.status})`);
});
