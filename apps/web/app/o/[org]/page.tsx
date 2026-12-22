import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";

import { api, data } from "@/lib/api";
import { LAST_BRAND_COOKIE, openingBrand } from "@/lib/last-brand";

export default async function OrganizationIndex({ params }: { params: Promise<{ org: string }> }) {
  const { org } = await params;
  const client = await api(`/o/${org}`);
  const brands = data(
    await client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } }),
  );
  // The brand used last, else the first active one.
  const first = openingBrand(brands, (await cookies()).get(LAST_BRAND_COOKIE)?.value, org);
  if (!first) notFound();
  redirect(`/o/${org}/b/${first.id}/home`);
}
