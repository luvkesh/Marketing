import { Badge } from "@mos/ui";
import { ChevronRight, Plus } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { Art } from "@/components/art";
import { WelcomeFrame } from "@/components/brand-mark";
import { api, data } from "@/lib/api";
import { initial } from "@/lib/names";
import { canOrgWide } from "@/lib/roles";

export const metadata: Metadata = { title: "Brands", robots: { index: false, follow: false } };

/**
 * The organization's brands (docs/APPLICATION_SITEMAP.md, org-level): open one, or add
 * another. Active brands come first; archived ones are listed after them, marked.
 */
export default async function Brands({ params }: { params: Promise<{ org: string }> }) {
  const { org } = await params;
  const client = await api(`/o/${org}/brands`);
  const [me, brands] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } }).then((r) => data(r)),
  ]);
  const membership = me.memberships.find((m) => m.organization_id === org);
  if (!membership) notFound();
  // A new brand is the whole business's: not for someone limited to some brands (t2-09).
  const mayAdd = canOrgWide(me, org, "brand.manage");
  const sorted = [...brands].sort(
    (a, b) => Number(a.status !== "active") - Number(b.status !== "active") || a.name.localeCompare(b.name),
  );
  return (
    <WelcomeFrame>
      <div className="w-full max-w-[34rem]">
        <div className="mb-8 flex flex-col items-center gap-4 text-center">
          <Art name="building" size={96} eager className="art-float" />
          <h1 className="mos-premium text-[2.25rem] leading-[1.1] text-balance">Brands</h1>
          <p className="max-w-sm text-[0.9375rem] leading-relaxed text-fg-muted">
            The brands of {membership.organization_name}. Each has its own goals, posts and accounts.
          </p>
        </div>
        <section aria-label="Brands" className="mos-liquid welcome-card p-3">
          {sorted.length === 0 ? (
            <p className="px-3 py-2.5 text-[0.875rem] text-fg-muted">No brands yet.</p>
          ) : (
            <ul className="flex flex-col">
              {sorted.map((b) => (
                <li key={b.id}>
                  <Link
                    className="group flex items-center gap-3 rounded-2xl px-3 py-2.5 transition-colors duration-150 hover:bg-fg/5"
                    href={`/o/${org}/b/${b.id}/home`}
                  >
                    <span aria-hidden="true" className="welcome-initial">
                      {initial(b.name)}
                    </span>
                    <span className="min-w-0 flex-1 truncate font-medium">{b.name}</span>
                    {b.status === "active" ? null : <Badge>Archived</Badge>}
                    <ChevronRight
                      aria-hidden="true"
                      className="size-4 text-fg-muted transition-transform duration-150 group-hover:translate-x-0.5"
                    />
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {mayAdd ? (
            <Link
              href={`/o/${org}/brands/new`}
              className="mt-1 flex items-center gap-3 rounded-2xl px-3 py-2.5 text-[0.875rem] font-medium transition-colors duration-150 hover:bg-fg/5"
            >
              <span aria-hidden="true" className="welcome-initial">
                <Plus className="size-4" />
              </span>
              Add a brand
            </Link>
          ) : null}
        </section>
        <p className="mt-6 text-center text-[0.8125rem]">
          <Link href="/o" className="text-fg-muted underline hover:text-fg">
            All businesses
          </Link>
        </p>
      </div>
    </WelcomeFrame>
  );
}
