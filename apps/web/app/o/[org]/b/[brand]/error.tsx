"use client";

import { useParams } from "next/navigation";

import { ErrorScreen } from "@/components/error-screen";

/**
 * A failure inside one brand page keeps the brand's menu (the layout above this boundary), so
 * the person can go elsewhere; the page itself shows what failed and a Try again.
 */
export default function BrandError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  const { org, brand } = useParams<{ org: string; brand: string }>();
  return (
    <div className="flex justify-center py-10">
      <ErrorScreen error={error} retry={retry} home={`/o/${org}/b/${brand}/home`} />
    </div>
  );
}
