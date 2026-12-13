import { Badge, InlineAlert } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { CommandPalette } from "@/components/command-palette";
import { SidebarNav } from "@/components/sidebar-nav";
import { api, data } from "@/lib/api";
import { deletionNotice, EXPORT_ROLES } from "@/lib/exports";
import { visibleNav } from "@/lib/nav";
import { pauseStatus } from "@/lib/pauses";

export default async function BrandShell({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/home`);
  const [me, organization, brands, pauses, deletion] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/governance/pauses", { params: { path: { org_id: org } } })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/deletion", { params: { path: { org_id: org } } }).then((r) => data(r)),
  ]);
  const current = brands.find((b) => b.id === brand);
  const membership = me.memberships.find((m) => m.organization_id === org);
  if (!current || !membership) notFound();
  // Control is always visible (UI_UX_DESIGN_SYSTEM.md): whether agents can act, on every page.
  const status = pauseStatus(pauses, brand);

  return (
    <div className="grid min-h-screen grid-cols-[15rem_1fr]">
      <aside className="flex flex-col gap-6 border-r border-border bg-surface p-4">
        <div>
          <Link href="/o" className="text-[13px] text-fg-muted hover:text-fg">
            {organization.name}
          </Link>
          <p className="mt-0.5 font-semibold">{current.name}</p>
          {organization.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          <Link
            href={`${base}/pauses`}
            aria-label={`Pause status: ${status.label}`}
            className="mt-2 block w-fit hover:opacity-80"
          >
            <Badge tone={status.tone}>{status.label}</Badge>
          </Link>
        </div>
        <CommandPalette base={base} items={visibleNav(membership.role)} />
        <SidebarNav base={base} items={visibleNav(membership.role)} />
        {brands.length > 1 ? (
          <div>
            <p className="mb-1 text-[12px] font-medium uppercase tracking-wide text-fg-muted">
              Brands
            </p>
            <ul className="flex flex-col gap-0.5">
              {brands
                .filter((b) => b.id !== brand)
                .map((b) => (
                  <li key={b.id}>
                    <Link className="text-sm text-fg-muted hover:text-fg" href={`/o/${org}/b/${b.id}/home`}>
                      {b.name}
                    </Link>
                  </li>
                ))}
            </ul>
          </div>
        ) : null}
        <div className="mt-auto border-t border-border pt-4 text-[13px]">
          <p className="truncate text-fg-muted" title={me.email}>
            {me.email}
          </p>
          <p className="mb-2 text-fg-muted">Role: {membership.role}</p>
          <form action="/auth/logout" method="post">
            <button type="submit" className="text-fg-muted underline hover:text-fg">
              Sign out
            </button>
          </form>
        </div>
      </aside>
      <main className="min-w-0 px-8 py-8">
        {deletion ? (
          <div className="mb-6" role="region" aria-label="Scheduled deletion">
            <InlineAlert tone="warning" title={deletionNotice(deletion)}>
              {EXPORT_ROLES.includes(membership.role) ? (
                <Link className="font-medium underline" href={`${base}/export`}>
                  Review or cancel the deletion
                </Link>
              ) : (
                "If this is a mistake, ask an owner to cancel it."
              )}
            </InlineAlert>
          </div>
        ) : null}
        {children}
      </main>
    </div>
  );
}
