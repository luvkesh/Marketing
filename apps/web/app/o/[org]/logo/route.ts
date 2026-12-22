import { createApiClient } from "@mos/api-client";
import { NextResponse } from "next/server";

import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";

/**
 * A business's logo for the account menu's switcher: a redirect to the short-lived link of
 * its first active brand's logo (the media library's, else the website scan's copy), read as
 * the signed-in account that belongs to the business. No content (204, not a 404 that browsers log as an error) when there is none, and the menu
 * shows the business's coloured letter instead.
 */
export async function GET(_request: Request, { params }: { params: Promise<{ org: string }> }) {
  const { org } = await params;
  const none = () => new NextResponse(null, { status: 204, headers: { "Cache-Control": "private, max-age=300" } });
  const session = await readSession(org);
  if (!session) return none();
  const client = createApiClient(config().apiUrl, session.accessToken);
  const brands = await client
    .GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } })
    .then((r) => r.data ?? null)
    .catch(() => null);
  const brand = brands?.find((b) => b.status === "active") ?? brands?.[0];
  if (!brand) return none();
  const url = await client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/logo", { params: { path: { org_id: org, brand_id: brand.id } } })
    .then((r) => r.data?.url ?? null)
    .catch(() => null);
  if (!url) return none();
  // The link lasts an hour; the browser may keep this answer for ten minutes of it.
  return NextResponse.redirect(url, { status: 302, headers: { "Cache-Control": "private, max-age=600" } });
}
