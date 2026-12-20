import { Badge, Card, cn, EmptyState, PageHeader } from "@mos/ui";
import { Workflow } from "lucide-react";
import Link from "next/link";

import { LiveRefresh } from "@/components/live-refresh";
import { api, data } from "@/lib/api";
import { eventsUrl } from "@/lib/live";
import {
  RUN_STATUS_LABEL,
  RUN_STATUSES,
  runLabel,
  runStatusFrom,
  stateLabel,
  stateTone,
  taskCounts,
} from "@/lib/workflows";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";


export default async function Workflows({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ status?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const status = runStatusFrom((await searchParams).status);
  const base = `/o/${org}/b/${brand}/workflows`;
  const client = await api(base);
  const runs = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/workflows", {
      params: { path: { org_id: org, brand_id: brand }, query: { status, limit: 50 } },
    }),
  );

  return (
    <>
      <PageHeader
        title="Review steps"
        description="Work done in several steps, such as the weekly review: who does what, in what order, and where it stands. Open one to see its steps or pause it."
      />
      <LiveRefresh url={eventsUrl(org, brand)} />
      <nav aria-label="Run status" className="mb-6 flex gap-1 border-b border-border">
        {RUN_STATUSES.map((s) => (
          <Link
            key={s}
            href={`${base}?status=${s}`}
            aria-current={s === status ? "page" : undefined}
            className={cn(
              "-mb-px border-b-2 px-3 py-2 text-sm",
              s === status ? "border-accent font-medium" : "border-transparent text-fg-muted hover:text-fg",
            )}
          >
            {RUN_STATUS_LABEL[s]}
          </Link>
        ))}
      </nav>
      {runs.length === 0 ? (
        <Card className="max-w-4xl">
          <EmptyState
            icon={Workflow}
            title={status === "all" ? "Nothing running yet" : `No ${RUN_STATUS_LABEL[status].toLowerCase()} runs`}
          >
            Work appears here when a schedule, an event or a person starts something with several steps for this brand.
          </EmptyState>
        </Card>
      ) : (
        <Card role="region" aria-label="Runs" className="max-w-5xl overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-[12px] uppercase tracking-wide text-fg-muted">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">Work</th>
                <th scope="col" className="px-4 py-2 font-medium">Status</th>
                <th scope="col" className="px-4 py-2 font-medium">Tasks</th>
                <th scope="col" className="px-4 py-2 font-medium">Started by</th>
                <th scope="col" className="px-4 py-2 font-medium">Started</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id} className="border-b border-border last:border-0">
                  <td className="px-4 py-2">
                    <Link className="font-medium underline-offset-2 hover:underline" href={`${base}/${run.id}`}>
                      {runLabel(run.definition_key, run.definition_version)}
                    </Link>
                  </td>
                  <td className="px-4 py-2">
                    <Badge tone={stateTone(run.state)}>{stateLabel(run.state)}</Badge>
                    {run.held_from ? (
                      <span className="ml-2 text-[13px] text-fg-muted">from {stateLabel(run.held_from).toLowerCase()}</span>
                    ) : null}
                  </td>
                  <td className="px-4 py-2 text-fg-muted">{taskCounts(run.tasks)}</td>
                  <td className="px-4 py-2 text-fg-muted">{stateLabel(run.trigger_type)}</td>
                  <td className="px-4 py-2 text-fg-muted">{when(run.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </>
  );
}
