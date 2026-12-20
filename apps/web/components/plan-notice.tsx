"use client";

import { InlineAlert } from "@mos/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { segmentOf } from "@/lib/nav";
import { NOTICE, type PlanNeed } from "@/lib/plan-features";

/**
 * Above a page whose feature the organization's plan leaves out: people can look around and
 * see what they would get; saving needs a higher plan (the API refuses with the same words).
 */
export function PlanNotice({
  base,
  plan,
  needs,
  labels,
}: {
  base: string;
  plan: string;
  needs: Record<string, PlanNeed>;
  labels: Record<string, string>;
}) {
  const segment = segmentOf(usePathname(), base);
  const need = segment ? needs[segment] : undefined;
  if (!segment || !need) return null;
  const own = NOTICE[segment];
  return (
    <div className="mb-6" role="region" aria-label="Plan needed">
      <InlineAlert tone="info" title={`${own?.title ?? labels[segment] ?? "This page"} is part of ${need.plans}`}>
        You are on {plan}.{" "}
        {own?.body ?? "Look around to see what you would get; new work here starts once you move up."}{" "}
        <Link className="font-medium underline" href={`${base}/plan`}>
          See Plan and usage
        </Link>
      </InlineAlert>
    </div>
  );
}
