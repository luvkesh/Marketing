import { createApiClient } from "@mos/api-client";
import { NextResponse } from "next/server";

import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";

/**
 * A competitor's logo for setup and the Competitors page: a redirect to the logo its own home
 * page declares (read by the API, kept there for a day). 404 when it has none, and `SiteLogo`
 * tries the usual icon addresses on its site, then shows its stand-in picture.
 */
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ org: string; brand: string; competitor: string }> },
) {
  const { org, brand, competitor } = await params;
  const none = () => new NextResponse(null, { status: 404, headers: { "Cache-Control": "private, max-age=600" } });
  const session = await readSession(org);
  if (!session) return none();
  const client = createApiClient(config().apiUrl, session.accessToken);
  const url = await client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors/{competitor_id}/logo", {
      params: { path: { org_id: org, brand_id: brand, competitor_id: competitor } },
    })
    .then((r) => r.data?.url ?? null)
    .catch(() => null);
  // The API gives https addresses only; anything else is refused here too.
  if (!url || !url.startsWith("https://")) return none();
  return NextResponse.redirect(url, { status: 302, headers: { "Cache-Control": "private, max-age=3600" } });
}
