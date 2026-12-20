import { Badge, Button, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";

const ACTOR_LABEL: Record<string, string> = { user: "Person", agent: "AI", system: "The app", platform: "Platform team" };

export default async function AuditLog({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ after?: string; verify?: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const { after, verify } = await searchParams;
  const afterSeq = Math.max(0, Number.parseInt(after ?? "0", 10) || 0);
  const base = `/o/${org}/b/${brand}/audit`;
  const client = await api(base);
  const [page, report] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/audit", {
        params: { path: { org_id: org }, query: { after_seq: afterSeq, limit: 50 } },
      })
      .then((r) => data(r)),
    verify
      ? client.GET("/api/v1/orgs/{org_id}/audit/verify", { params: { path: { org_id: org } } }).then((r) => data(r))
      : null,
  ]);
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
              The first altered entry is #{report.first_broken_seq}
            </InlineAlert>
          )}
        </div>
      ) : null}
      {page.items.length === 0 ? (
        <EmptyState title="Nothing recorded yet" />
      ) : (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th className="px-4 py-2 font-medium">#</th>
                <th className="px-4 py-2 font-medium">When</th>
                <th className="px-4 py-2 font-medium">Action</th>
                <th className="px-4 py-2 font-medium">Who</th>
                <th className="px-4 py-2 font-medium">What it changed</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {page.items.map((e) => (
                <tr key={e.seq}>
                  <td className="px-4 py-2 font-mono text-[12px]">{e.seq}</td>
                  <td className="px-4 py-2 whitespace-nowrap">
                    {dateTime(e.occurred_at, zone)}
                  </td>
                  <td className="px-4 py-2 font-mono text-[12px]">{e.action}</td>
                  <td className="px-4 py-2">
                    <Badge tone={e.actor_type === "user" ? "neutral" : "info"}>{ACTOR_LABEL[e.actor_type] ?? e.actor_type}</Badge>
                  </td>
                  <td className="px-4 py-2 text-fg-muted">{e.entity_type.replaceAll("_", " ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {page.next_after_seq ? (
        <Button asChild variant="secondary" size="sm" className="mt-4">
          <Link href={`${base}?after=${page.next_after_seq}`}>Older entries</Link>
        </Button>
      ) : null}
    </>
  );
}
