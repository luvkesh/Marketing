import { notFound, redirect } from "next/navigation";

import { api, data } from "@/lib/api";

export default async function OrganizationIndex({ params }: { params: Promise<{ org: string }> }) {
  const { org } = await params;
  const client = await api(`/o/${org}`);
  const brands = data(
    await client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } }),
  );
  const first = brands.find((b) => b.status === "active") ?? brands[0];
  if (!first) notFound();
  redirect(`/o/${org}/b/${first.id}/home`);
}
