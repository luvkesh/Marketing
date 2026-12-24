import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";

import { api, data } from "@/lib/api";
import { LAST_BRAND_COOKIE, openingBrand, samePage } from "@/lib/last-brand";

/**
 * Opens a business on the brand used last there, else its first active one. `page=<name>`
 * (from the business switcher) keeps the same kind of page, such as Competitors.
 */
export default async function OrganizationIndex({
  params,
  searchParams,
}: {
  params: Promise<{ org: string }>;
  searchParams: Promise<{ page?: string }>;
}) {
  const { org } = await params;
  const { page } = await searchParams;
  const client = await api(`/o/${org}`);
  const brands = data(
    await client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } }),
  );
  // The brand used last, else the first active one.
  const first = openingBrand(brands, (await cookies()).get(LAST_BRAND_COOKIE)?.value, org);
  if (!first) notFound();
  redirect(`/o/${org}/b/${first.id}/${samePage(page)}`);
}
