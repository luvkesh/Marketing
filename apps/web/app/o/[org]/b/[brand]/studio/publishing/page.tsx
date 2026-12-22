import { Badge, Card, EmptyState, PageHeader } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { placement } from "@/lib/calendar";
import {
  attemptsText,
  byUrgency,
  inZone,
  needingAttention,
  postHeadline,
  postLinkText,
  publicationStatus,
  supersededIds,
} from "@/lib/publishing";

/** Every scheduled, published and hand-posted publication of the brand (backlog 5.4.7). */
export default async function Publishing({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/studio`;
  const client = await api(`${base}/publishing`);
  const path = { org_id: org, brand_id: brand };
  const [brandRow, publications, accounts] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publishing/accounts", { params: { path } }).then(data),
  ]);
  const accountName = new Map(accounts.map((a) => [a.account_id, a.display_name]));
  const rows = byUrgency(publications);
  const attention = needingAttention(rows).length;
  const replaced = supersededIds(rows);
  return (
    <>
      <PageHeader
        title="Publishing"
        description={`Where approved channel versions go out and how they did. Times are in ${brandRow.timezone}. A post counts as published only once the platform shows it is live.`}
      />
      <p className="mb-4 text-[13px]">
        <Link className="text-accent hover:underline" href={base}>
          ← Studio
        </Link>
      </p>
      {attention ? (
        <p className="mb-4 text-[13px]" data-testid="attention">
          {attention === 1 ? "1 publication needs a person." : `${attention} publications need a person.`}
        </p>
      ) : null}
      <Card className="overflow-x-auto p-0">
        {rows.length === 0 ? (
          <div className="p-5">
            <EmptyState title="Nothing scheduled yet">Schedule an approved channel version from its page in the Studio.</EmptyState>
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th className="px-4 py-2 font-medium">When</th>
                <th className="px-4 py-2 font-medium">What</th>
                <th className="px-4 py-2 font-medium">Where</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium">Why</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((p) => {
                const status = publicationStatus(p.status);
                return (
                  <tr key={p.id} data-testid="publication-row">
                    <td className="px-4 py-2 whitespace-nowrap">
                      {inZone(p.published_at ?? p.scheduled_at, brandRow.timezone)}
                    </td>
                    <td className="px-4 py-2">
                      <Link className="font-medium hover:underline" href={`${base}/adaptations/${p.adaptation_id}`}>
                        {postHeadline(p.content) ?? placement(p)}
                      </Link>
                      {postHeadline(p.content) ? (
                        <span className="block text-[12px] text-fg-muted">{placement(p)}</span>
                      ) : null}
                    </td>
                    <td className="px-4 py-2">
                      {p.integration_account_id
                        ? (accountName.get(p.integration_account_id) ?? "A disconnected account")
                        : "By hand"}
                      {p.data_realm === "demo" ? (
                        <>
                          {" "}
                          <Badge tone="warning">Demo data</Badge>
                        </>
                      ) : null}
                    </td>
                    <td className="px-4 py-2">
                      <Badge tone={status.tone}>{status.label}</Badge>
                      {attemptsText(p) ? <span className="block text-[12px] text-fg-muted">{attemptsText(p)}</span> : null}
                    </td>
                    <td className="px-4 py-2 text-[13px]">
                      {p.reason ?? (p.mode === "assisted" && p.status === "awaiting_person" ? p.mode_reason : null) ?? ""}
                      {replaced.has(p.id) ? <span className="block text-fg-muted">Scheduled again since.</span> : null}
                      {p.status === "awaiting_person" ? (
                        <>
                          {" "}
                          <Link className="text-accent hover:underline" href={`${base}/adaptations/${p.adaptation_id}`}>
                            Copy and media to post
                          </Link>
                        </>
                      ) : null}
                      {p.url && p.status !== "deleted" ? (
                        <>
                          {" "}
                          <a className="text-accent hover:underline" href={p.url} target="_blank" rel="noreferrer">
                            {postLinkText(p.status)}
                          </a>
                        </>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
