import "server-only";

import { cache } from "react";

import { api, data } from "./api";

/**
 * The brand's time zone ("Asia/Kolkata"), read once per request however many parts of a
 * page ask. Use it with lib/when.ts to show moments on the brand's own clock.
 */
export const brandTimeZone = cache(async (org: string, brand: string): Promise<string> => {
  const returnTo = `/o/${org}/b/${brand}/home`;
  const client = await api(returnTo);
  const row = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path: { org_id: org, brand_id: brand } } }),
    returnTo,
  );
  return row.timezone;
});
