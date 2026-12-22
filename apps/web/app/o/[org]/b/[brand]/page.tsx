import { redirect } from "next/navigation";

/** A brand's own address with no page after it (a trimmed or shared link) opens its Home. */
export default async function BrandIndex({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  redirect(`/o/${encodeURIComponent(org)}/b/${encodeURIComponent(brand)}/home`);
}
