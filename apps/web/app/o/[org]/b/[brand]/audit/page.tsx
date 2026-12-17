import { Badge, Button, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";

export default async function AuditLog({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ after?: string; verify?: string }>;
}) {
  const { org, brand } = await params;
  const { after, verify } = await searchParams;
  const afterSeq = Math.max(0, Number.parseInt(after ?? "0", 10) || 0);
  const base = `/o/${org}/b/${brand}/audit`;
  const client = await api(base);
  const page = data(
    await client.GET("/api/v1/orgs/{org_id}/audit", {
      params: { path: { org_id: org }, query: { after_seq: afterSeq, limit: 50 } },
    }),
  );
  const report = verify
    ? data(await client.GET("/api/v1/orgs/{org_id}/audit/verify", { params: { path: { org_id: org } } }))
    : null;
  return (
    <>
      <PageHeader
        title="Activity history"
        description="Every change, append-only and hash-chained."
        actions={
          <Button asChild variant="secondary" size="sm">
            <Link href={`${base}?verify=1`}>Verify chain</Link>
          </Button>
        }
      />
      {report ? (
        <div className="mb-4">
          {report.ok ? (
            <InlineAlert tone="success" title={`Chain intact: ${report.events_checked} events checked`} />
          ) : (
            <InlineAlert tone="danger" title="Chain broken">
              First broken event: #{report.first_broken_seq}
            </InlineAlert>
          )}
        </div>
      ) : null}
      {page.items.length === 0 ? (
        <EmptyState title="No events yet" />
      ) : (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th className="px-4 py-2 font-medium">#</th>
                <th className="px-4 py-2 font-medium">When</th>
                <th className="px-4 py-2 font-medium">Action</th>
                <th className="px-4 py-2 font-medium">Actor</th>
                <th className="px-4 py-2 font-medium">Entity</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {page.items.map((e) => (
                <tr key={e.seq}>
                  <td className="px-4 py-2 font-mono text-[12px]">{e.seq}</td>
                  <td className="px-4 py-2 whitespace-nowrap">
                    {new Date(e.occurred_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}
                  </td>
                  <td className="px-4 py-2 font-mono text-[12px]">{e.action}</td>
                  <td className="px-4 py-2">
                    <Badge tone={e.actor_type === "user" ? "neutral" : "info"}>{e.actor_type}</Badge>
                  </td>
                  <td className="px-4 py-2 text-fg-muted">{e.entity_type}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {page.next_after_seq ? (
        <Button asChild variant="secondary" size="sm" className="mt-4">
          <Link href={`${base}?after=${page.next_after_seq}`}>Older events</Link>
        </Button>
      ) : null}
    </>
  );
}
