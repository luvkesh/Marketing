import { Badge, Button, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { api, data, ownRoles } from "@/lib/api";
import { SELF_APPROVED_LABEL } from "@/lib/approvals";
import { auditActionLabel, auditChange, auditPerson } from "@/lib/audit-log";
import { brandTimeZone } from "@/lib/brand-time";
import { whoCan } from "@/lib/roles";
import { dateTime } from "@/lib/when";

const ACTOR_LABEL: Record<string, string> = { agent: "AI", system: "The app", platform: "Platform team" };

export default async function AuditLog({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ before?: string; verify?: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const { before, verify } = await searchParams;
  // Newest first: what happened lately is on the first page, and "Older entries" goes back.
  const beforeSeq = Number.parseInt(before ?? "", 10);
  const older = Number.isSafeInteger(beforeSeq) && beforeSeq > 0 ? beforeSeq : undefined;
  const base = `/o/${org}/b/${brand}/audit`;
  const client = await api(base);
  const listed = await client.GET("/api/v1/orgs/{org_id}/audit", {
    params: { path: { org_id: org }, query: { newest_first: true, before_seq: older, limit: 50 } },
  });
  if (listed.response.status === 403) {
    // The menu hides this page from roles without audit access; a typed address says why.
    return (
      <>
        <PageHeader title="Activity history" />
        <InlineAlert tone="info" title={`${whoCan("audit.read", { roles: await ownRoles(client, org) })} see the activity history.`} />
      </>
    );
  }
  const [page, members, brands, report, roleList] = await Promise.all([
    Promise.resolve(data(listed)),
    // Every role can read the member list; it turns a person's id into their name.
    client.GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: org } } }).then((r) => (r.data ? r.data : [])),
    // Names the brand a pause covered.
    client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } }).then((r) => (r.data ? r.data : [])),
    verify
      ? client.GET("/api/v1/orgs/{org_id}/audit/verify", { params: { path: { org_id: org } } }).then((r) => data(r))
      : null,
    // Names the business's own roles in team changes (retired ones too).
    client.GET("/api/v1/orgs/{org_id}/roles", { params: { path: { org_id: org } } }).then((r) => r.data ?? null),
  ]);
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const roleName = (id: string) => roleList?.custom.find((r) => r.id === id)?.name;
  return (
    <>
      <PageHeader
        title="Activity history"
        description="Every change, by people and by the AI. Entries can't be edited or removed, and each links to the one before, so tampering shows."
        actions={
          <Button asChild variant="secondary" size="sm">
            <Link href={`${base}?verify=1`}>Check nothing was altered</Link>
          </Button>
        }
      />
      {report ? (
        <div className="mb-4">
          {report.ok ? (
            <InlineAlert tone="success" title={`Nothing was altered: ${report.events_checked} entries checked`} />
          ) : (
            <InlineAlert tone="danger" title="Something was altered">
              The first altered entry is number {report.first_broken_seq}
            </InlineAlert>
          )}
        </div>
      ) : null}
      {page.items.length === 0 ? (
        <EmptyState title="Nothing recorded yet" />
      ) : (
        <Card className="overflow-x-auto p-0" role="region" aria-label="Activity history entries" tabIndex={0}>
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th className="px-4 py-2 font-medium">When</th>
                <th className="px-4 py-2 font-medium">Action</th>
                <th className="px-4 py-2 font-medium">Who</th>
                <th className="px-4 py-2 font-medium">What it changed</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {page.items.map((e) => (
                <tr key={e.seq}>
                  <td className="px-4 py-2 whitespace-nowrap">
                    {dateTime(e.occurred_at, zone)}
                  </td>
                  <td className="px-4 py-2" title={e.action}>
                    <span className="flex flex-wrap items-center gap-2">
                      {auditActionLabel(e.action)}
                      {e.data.self_approved === true ? <Badge tone="info">{SELF_APPROVED_LABEL}</Badge> : null}
                    </span>
                  </td>
                  <td className="px-4 py-2">
                    {e.actor_type === "user" ? (
                      auditPerson(e.actor_id, members)
                    ) : (
                      <Badge tone="info">{ACTOR_LABEL[e.actor_type] ?? "The app"}</Badge>
                    )}
                  </td>
                  <td className="px-4 py-2 text-fg-muted wrap-anywhere">{auditChange(e, members, page.items, brandName, roleName)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        {older ? (
          <Button asChild variant="secondary" size="sm">
            <Link href={base}>Latest entries</Link>
          </Button>
        ) : null}
        {page.next_before_seq ? (
          <Button asChild variant="secondary" size="sm">
            <Link href={`${base}?before=${page.next_before_seq}`}>Older entries</Link>
          </Button>
        ) : null}
      </div>
    </>
  );
}
