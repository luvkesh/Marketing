import { Badge, Card, Disclosure, EmptyState, InlineAlert, PageHeader, Tabs, TabsContent, TabsList, TabsTrigger } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { recordMetadata } from "@/lib/record-title";
import { formatNanos, share } from "@/lib/costs";
import { spendLabel } from "@/lib/workflows";
import {
  activityLabel,
  agentDoes,
  agentName,
  departmentName,
  durationLabel,
  escalationLabel,
  reasonLabel,
  EXECUTION_STATUSES,
  handovers,
  objectiveLabel,
  paragraphs,
  prohibitedLabel,
  requestedLabel,
  requesterLabel,
  RUNTIME_LABEL,
  shownVersion,
  STANDING,
  statusFrom,
  statusLabel,
  statusTone,
  VERSION_STATUS,
} from "@/lib/workforce";
import { brandTimeZone } from "@/lib/brand-time";
import { pauseStatus } from "@/lib/pauses";
import { dateTime } from "@/lib/when";

const list = (items: readonly string[]) =>
  items.length ? items.join(", ") : "None";

/** When a filter finds no runs, in words. */
const NONE_WITH: Record<string, string> = {
  succeeded: "No runs succeeded",
  escalated: "No runs were handed over",
  failed: "No runs failed",
  blocked: "No runs were blocked",
};

/** The tab names the AI helper ("CMO planner · AI team"); its name comes from its id, no read needed. */
export async function generateMetadata({ params }: { params: Promise<{ org: string; brand: string; agent: string }> }) {
  return recordMetadata(agentName(decodeURIComponent((await params).agent)), "workforce");
}

export default async function Agent({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; agent: string }>;
  searchParams: Promise<{ status?: string | string[] }>;
}) {
  const { org, brand, agent } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const id = decodeURIComponent(agent);
  const status = statusFrom((await searchParams).status);
  const brandBase = `/o/${org}/b/${brand}`;
  const base = `${brandBase}/workforce/${encodeURIComponent(id)}`;
  const client = await api(base);
  const detail = data(
    await client.GET(
      "/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}",
      {
        params: {
          path: { org_id: org, brand_id: brand, agent_id: id },
          query: { days: 30, limit: 50, ...(status ? { status } : {}) },
        },
      },
    ),
    base,
  );
  const shown = shownVersion(detail);
  const name = agentName(detail.id);
  // A pause over the brand stops this helper too, whatever its own status says.
  const paused = pauseStatus(
    data(await client.GET("/api/v1/orgs/{org_id}/governance/pauses", { params: { path: { org_id: org } } }), base),
    brand,
  );

  return (
    <>
      <p className="mb-2 text-sm">
        <Link className="text-accent hover:underline" href={`${brandBase}/workforce`}>
          AI team
        </Link>{" "}
        / {departmentName(detail.department)}
      </p>
      <PageHeader title={name} description={agentDoes(detail.id, shown?.role ?? "")} />
      {paused.tone === "danger" ? (
        <div className="mb-4">
          <InlineAlert tone="warning" title={`${paused.label}. ${name} does nothing new until the pause is lifted.`}>
            <Link className="font-medium underline" href={`${brandBase}/pauses`}>
              Open Pause
            </Link>
          </InlineAlert>
        </div>
      ) : null}
      <Tabs defaultValue="overview">
        <TabsList aria-label="About this AI helper">
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="what">What it does</TabsTrigger>
          <TabsTrigger value="versions">Versions and tests</TabsTrigger>
          {shown ? <TabsTrigger value="instructions">Instructions</TabsTrigger> : null}
        </TabsList>
        <TabsContent value="overview" className="flex flex-col gap-4">
          <Card
            role="region"
            aria-label="Activity"
            className="flex flex-wrap gap-x-10 gap-y-3 text-sm"
          >
            <div>
              <p className="text-[0.8125rem] text-fg-muted">
                Runs, last {detail.days} days
              </p>
              <p className="font-medium">{activityLabel(detail.activity)}</p>
            </div>
            <div>
              <p className="text-[0.8125rem] text-fg-muted">AI cost</p>
              <p className="font-medium">
                {spendLabel(detail.activity.cost_nanos)}
              </p>
            </div>
            <div>
              <p className="text-[0.8125rem] text-fg-muted">Last run</p>
              <p className="font-medium">
                {detail.activity.last_run_at
                  ? when(detail.activity.last_run_at)
                  : "Never"}
              </p>
            </div>
          </Card>
          <Card
            role="region"
            aria-label="Recent runs"
            className="flex flex-col gap-3 overflow-x-auto"
          >
            <h2 className="font-medium">Recent runs</h2>
            <nav aria-label="Filter runs" className="mos-segmented">
              {[null, ...EXECUTION_STATUSES].map((s) => (
                <Link
                  key={s ?? "all"}
                  href={s ? `${base}?status=${s}` : base}
                  aria-current={s === status ? "page" : undefined}
                >
                  {s ? statusLabel(s) : "All"}
                </Link>
              ))}
            </nav>
            {detail.executions.length === 0 ? (
              <EmptyState
                title={
                  status
                    ? (NONE_WITH[status] ?? `No ${statusLabel(status).toLowerCase()} runs`)
                    : "No runs for this brand yet"
                }
              >
                It runs when a review step gives it a task.
              </EmptyState>
            ) : (
              <table className="w-full text-sm">
                <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                  <tr>
                    <th className="py-2 pr-3 font-medium">When</th>
                    <th className="py-2 pr-3 font-medium">Outcome</th>
                    <th className="py-2 pr-3 font-medium">AI cost</th>
                    <th className="py-2 pr-3 font-medium">Took</th>
                    <th className="py-2 pr-3 font-medium">For</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {detail.executions.map((e) => (
                    <tr key={e.id} className="align-top">
                      <td className="py-2 pr-3 whitespace-nowrap">
                        <Link className="text-accent hover:underline" href={`${base}/runs/${e.id}`}>
                          {when(e.created_at)}
                        </Link>
                        <span className="block text-[0.75rem] text-fg-muted">
                          version {e.agent_version}
                        </span>
                      </td>
                      <td className="py-2 pr-3">
                        <Badge tone={statusTone(e.status)}>
                          {statusLabel(e.status)}
                        </Badge>
                        {e.reason ? (
                          <span className="block text-[0.8125rem] text-fg-muted">
                            {reasonLabel(e.reason)}
                          </span>
                        ) : null}
                        {e.escalated_to ? (
                          <span className="block text-[0.8125rem] text-fg-muted">
                            to {escalationLabel(e.escalated_to)}
                          </span>
                        ) : null}
                      </td>
                      <td className="py-2 pr-3 whitespace-nowrap">
                        {formatNanos(e.cost_nanos, e.currency)}
                        <span className="block text-[0.75rem] text-fg-muted">
                          {share(e.cost_nanos, e.cost_limit_nanos)} of its limit
                          {e.over_limit ? " · over the limit" : ""}
                        </span>
                      </td>
                      <td className="py-2 pr-3 whitespace-nowrap">
                        {durationLabel(e.latency_ms)}
                        <span className="block text-[0.75rem] text-fg-muted">
                          {e.steps} step{e.steps === 1 ? "" : "s"},{" "}
                          {e.tool_calls} look-up
                          {e.tool_calls === 1 ? "" : "s"}
                        </span>
                      </td>
                      <td className="py-2 pr-3">
                        {e.run_id ? (
                          <Link
                            className="underline"
                            href={`${brandBase}/workflows/${e.run_id}`}
                          >
                            The work it was part of
                          </Link>
                        ) : (
                          requesterLabel(
                            e.requested_by_type,
                            e.requested_by_ref,
                          )
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="text-[0.75rem] text-fg-muted">
              The latest 50, newest first, whatever their age.
            </p>
          </Card>
        </TabsContent>
        <TabsContent value="what">
          {shown ? (
            <Card
              role="region"
              aria-label="Definition"
              className="flex max-w-3xl flex-col gap-3"
            >
              <h2 className="font-medium">What it does</h2>
              <dl className="grid gap-x-3 gap-y-2 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
                <dt className="text-fg-muted">Responsibilities</dt>
                <dd>
                  <ul className="list-disc pl-4">
                    {shown.responsibilities.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                </dd>
                <dt className="text-fg-muted">May ask for</dt>
                <dd>{requestedLabel(shown.actions_requested)}</dd>
                <dt className="text-fg-muted">Never asks for</dt>
                <dd>{prohibitedLabel(shown.actions_prohibited)}</dd>
                <dt className="text-fg-muted">Cost limit</dt>
                <dd>
                  {formatNanos(shown.cost_limit_nanos, shown.cost_currency)} per
                  run
                </dd>
                <dt className="text-fg-muted">Hands over to</dt>
                <dd>
                  <ul>
                    {handovers(shown.escalation).map(([when, target]) => (
                      <li key={when}>
                        {when}: {target}
                      </li>
                    ))}
                  </ul>
                </dd>
                <dt className="text-fg-muted">Judged on</dt>
                <dd>
                  {list(
                    shown.performance_objectives.map(objectiveLabel),
                  )}
                </dd>
              </dl>
              <Disclosure label="Show technical details" openLabel="Hide technical details">
                <dl className="grid gap-x-3 gap-y-2 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
                  <dt className="text-fg-muted">Definition</dt>
                  <dd className="font-mono text-[0.75rem]">
                    {detail.id}@{shown.version}
                  </dd>
                  <dt className="text-fg-muted">Works as</dt>
                  <dd>
                    {RUNTIME_LABEL[shown.runtime_template] ??
                      shown.runtime_template}
                  </dd>
                  <dt className="text-fg-muted">Model route</dt>
                  <dd className="font-mono text-[0.75rem]">{shown.task_type}</dd>
                  <dt className="text-fg-muted">Reads</dt>
                  <dd>
                    {list(shown.memory_scopes.map((s) => s.replaceAll("_", " ")))}
                  </dd>
                  <dt className="text-fg-muted">Read-only tools</dt>
                  <dd className="font-mono text-[0.75rem]">
                    {list(shown.tools_allowed)}
                  </dd>
                  <dt className="text-fg-muted">Contracts</dt>
                  <dd className="font-mono text-[0.75rem]">
                    {shown.input_contract} → {shown.output_contract}
                  </dd>
                </dl>
              </Disclosure>
            </Card>
          ) : (
            <EmptyState title="No version to describe yet" />
          )}
        </TabsContent>
        <TabsContent value="versions">
          <Card
            role="region"
            aria-label="Versions"
            className="flex max-w-3xl flex-col gap-3"
          >
            <h2 className="font-medium">Versions and tests</h2>
            <p className="text-[0.8125rem] text-fg-muted">
              {detail.eval_set
                ? `Test set: ${detail.eval_set.cases} questions, ${detail.eval_set.adversarial} of them tricky on purpose. A version is used only after scoring at least 80% and no lower than the one before.`
                : "No test set yet."}
            </p>
            <ul className="flex flex-col gap-2">
              {detail.versions.map((v) => {
                const standing = STANDING[v.evaluation.standing];
                return (
                  <li
                    key={v.version}
                    aria-label={`Version ${v.version}`}
                    className="flex flex-col gap-1 rounded-md border border-border p-3 text-[0.8125rem]"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">Version {v.version}</span>
                      <Badge tone={VERSION_STATUS[v.status].tone}>
                        {VERSION_STATUS[v.status].label}
                      </Badge>
                      <Badge tone={standing.tone}>{standing.label}</Badge>
                    </div>
                    <p className="text-fg-muted">
                      {v.evaluation.score !== null
                        ? `Scored ${Math.round(v.evaluation.score * 100)}% on ${v.evaluation.cases ?? 0} questions${v.evaluation.run_on ? ` on ${v.evaluation.run_on}` : ""}${v.evaluation.baseline && v.evaluation.baseline_score !== null ? `; ${v.evaluation.baseline} scored ${Math.round(v.evaluation.baseline_score * 100)}%` : ""}.`
                        : standing.hint}
                    </p>
                  </li>
                );
              })}
            </ul>
            {detail.versions.length ? (
              <Disclosure label="Show technical details" openLabel="Hide technical details">
                <ul className="flex flex-col gap-1 font-mono text-[0.6875rem] text-fg-muted">
                  {detail.versions.map((v) => (
                    <li key={v.version}>
                      {detail.id}@{v.version} · fingerprint {v.fingerprint.slice(0, 12)}
                    </li>
                  ))}
                </ul>
              </Disclosure>
            ) : null}
          </Card>
        </TabsContent>
        {shown ? (
          <TabsContent value="instructions">
            <Card
              role="region"
              aria-label="Instructions"
              className="flex max-w-3xl flex-col gap-2"
            >
              <h2 className="font-medium">
                Instructions (version {shown.version})
              </h2>
              <p className="text-[0.8125rem] text-fg-muted">
                What it is told on every run. Changing them makes a new
                version, which must pass its tests first.
              </p>
              <div className="flex max-h-[32rem] flex-col gap-2 overflow-auto rounded-md border border-border bg-surface-muted p-3 text-[0.8125rem]">
                {paragraphs(shown.instructions).map((p) => (
                  <p key={p}>{p}</p>
                ))}
              </div>
            </Card>
          </TabsContent>
        ) : null}
      </Tabs>
    </>
  );
}
