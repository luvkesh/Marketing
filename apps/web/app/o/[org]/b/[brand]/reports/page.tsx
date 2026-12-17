import { Badge, Card, EmptyState, PageHeader } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { periodLabel, reportCounts, when } from "@/lib/scheduled-tasks";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const LIMIT = 100;

export default async function SavedReports({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const task = query.task && UUID.test(query.task) ? query.task : undefined;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/reports`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [reports, tasks] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/results-reports", {
        params: { path, query: { task_id: task, limit: LIMIT } },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", { params: { path, query: { limit: 200 } } })
      .then((r) => data(r, returnTo)),
  ]);
  const taskTitle = new Map(tasks.map((t) => [t.id, t.title]));
  const filtered = task ? (taskTitle.get(task) ?? "a removed task") : null;

  return (
    <>
      <PageHeader
        title="Saved reports"
        description="Results summaries your scheduled tasks saved, newest period first. Each number is kept exactly as it was worked out then, with how it was classified; a missing one says why instead of showing zero."
      />
      {filtered ? (
        <p className="mb-4 text-[13px] text-fg-muted">
          Showing the reports of {filtered}.{" "}
          <Link href={returnTo} className="text-accent hover:underline">
            Show all reports
          </Link>
        </p>
      ) : null}
      {reports.length === 0 ? (
        <Card>
          <EmptyState title="No saved reports yet">
            Set up a results summary under{" "}
            <Link href={`${base}/schedules`} className="text-accent hover:underline">
              Scheduled tasks
            </Link>
            . Each time it runs, its report appears here.
          </EmptyState>
        </Card>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Saved reports">
          {reports.map((r) => (
            <li key={r.id}>
              <Card className="flex flex-col gap-1 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <Link href={`${returnTo}/${r.id}`} className="font-medium text-accent hover:underline">
                    {r.title}: {periodLabel(r)}
                  </Link>
                  {r.provisional ? <Badge tone="info">Provisional</Badge> : null}
                  {r.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  {r.data_realm === "test" ? <Badge tone="warning">Test data</Badge> : null}
                </div>
                <p className="text-[13px] text-fg-muted">
                  {reportCounts(r.kpis)} · from {taskTitle.get(r.task_id) ?? "a removed task"} · saved {when(r.created_at, r.timezone)}
                </p>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
