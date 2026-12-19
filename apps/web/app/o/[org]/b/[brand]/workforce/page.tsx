import { Badge, Card, PageHeader, Term } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { spendLabel } from "@/lib/workflows";
import {
  activityLabel,
  type AgentSummary,
  agentName,
  departmentName,
  departmentTerm,
  VERSION_STATUS,
} from "@/lib/workforce";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";


function AgentRow({ agent, href, when }: { agent: AgentSummary; href: string; when: (iso: string) => string }) {
  const name = agentName(agent.id);
  return (
    <li
      aria-label={name}
      className="flex flex-col gap-1 rounded-md border border-border p-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Link
          className="font-medium underline-offset-2 hover:underline"
          href={href}
        >
          {name}
        </Link>
        <Badge tone={VERSION_STATUS[agent.status].tone}>
          {VERSION_STATUS[agent.status].label}
        </Badge>
      </div>
      <p className="text-[13px] text-fg-muted">{agent.role}</p>
      <p className="text-[13px]">
        {activityLabel(agent.activity)}
        {agent.activity.executions > 0
          ? ` · ${spendLabel(agent.activity.cost_nanos)}`
          : ""}
        {agent.activity.last_run_at
          ? ` · last ${when(agent.activity.last_run_at)}`
          : ""}
      </p>
    </li>
  );
}

export default async function Workforce({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const base = `/o/${org}/b/${brand}/workforce`;
  const client = await api(base);
  const view = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents", {
      params: { path: { org_id: org, brand_id: brand }, query: { days: 30 } },
    }),
    base,
  );
  const all = [...view.cmo, ...view.departments.flatMap((d) => d.agents)];
  const active = all.filter((a) => a.status === "active").length;
  const runs = all.reduce((n, a) => n + a.activity.executions, 0);
  const spend: Record<string, number> = {};
  for (const a of all) {
    for (const [currency, nanos] of Object.entries(a.activity.cost_nanos))
      spend[currency] = (spend[currency] ?? 0) + nanos;
  }
  const href = (id: string) => `${base}/${encodeURIComponent(id)}`;

  return (
    <>
      <PageHeader
        title="AI team"
        description="Your AI team, by department, led by the AI CMO. They only read and suggest: anything going out must first pass your pauses, AI permissions and rules. Numbers cover this brand over the last 30 days."
      />
      <div className="flex flex-col gap-6">
        <Card
          role="region"
          aria-label="Summary"
          className="flex flex-wrap gap-x-10 gap-y-3 text-sm"
        >
          <div>
            <p className="text-[13px] text-fg-muted">AI helpers in use</p>
            <p className="text-lg font-medium">{active}</p>
          </div>
          <div>
            <p className="text-[13px] text-fg-muted">
              Runs, last {view.days} days
            </p>
            <p className="text-lg font-medium">{runs}</p>
          </div>
          <div>
            <p className="text-[13px] text-fg-muted">
              AI cost, last {view.days} days
            </p>
            <p className="text-lg font-medium">{spendLabel(spend)}</p>
          </div>
        </Card>
        <Card role="region" aria-label="AI CMO" className="flex flex-col gap-3">
          <h2 className="font-medium">
            <Term
              term="CMO (chief marketing officer)"
              explanation="The head of marketing: here, the AI that plans the work and hands it out."
            >
              AI CMO
            </Term>
          </h2>
          <p className="text-[13px] text-fg-muted">
            Plans the work and hands it to the departments, step by step.
          </p>
          {view.cmo.length === 0 ? (
            <p className="text-sm text-fg-muted">No AI helpers here yet.</p>
          ) : (
            <ul className="grid gap-3 md:grid-cols-2">
              {view.cmo.map((a) => (
                <AgentRow when={when} key={a.id} agent={a} href={href(a.id)} />
              ))}
            </ul>
          )}
        </Card>
        <div className="grid items-start gap-4 lg:grid-cols-2 2xl:grid-cols-3">
          {view.departments.map((d) => {
            const name = departmentName(d.key);
            return (
              <Card
                key={d.key}
                role="region"
                aria-label={name}
                className="flex flex-col gap-3"
              >
                <h2 className="font-medium">
                  {departmentTerm(d.key) ? (
                    <Term term={departmentTerm(d.key)!} explanation={`What marketers call this department (${d.code}).`}>
                      {name}
                    </Term>
                  ) : (
                    name
                  )}
                </h2>
                {d.agents.length === 0 ? (
                  <p className="text-[13px] text-fg-muted">
                    No AI helpers here yet. They are added as the product grows.
                  </p>
                ) : (
                  <ul className="flex flex-col gap-3">
                    {d.agents.map((a) => (
                      <AgentRow when={when} key={a.id} agent={a} href={href(a.id)} />
                    ))}
                  </ul>
                )}
              </Card>
            );
          })}
        </div>
      </div>
    </>
  );
}
