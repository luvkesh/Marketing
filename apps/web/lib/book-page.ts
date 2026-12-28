import "server-only";

import { createPublicApiClient, type Schemas } from "@mos/api-client";
import { cache } from "react";

import { isBookToken } from "./booking";
import { config } from "./config";

/**
 * A lead's booking page (Lead Hunter part 3). The person who opens it has no account here:
 * the signed token in the address is all the API needs, and it grants nothing but reading
 * the free times and booking one call for that lead.
 */
export type BookPage = Schemas["PublicBookingOut"];

/** What the page shows; null when the page is not ours or the business takes no calls. */
export const readBookPage = cache(async function readBookPage(token: string): Promise<BookPage | null> {
  if (!isBookToken(token)) return null;
  const result = await createPublicApiClient(config().apiUrl).GET("/api/v1/book/{token}", {
    params: { path: { token } },
    cache: "no-store",
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The booking page could not be read (${result.response.status})`);
});
