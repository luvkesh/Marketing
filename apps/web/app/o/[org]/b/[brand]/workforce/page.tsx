import { InlineAlert, Term } from "@mos/ui";
import Link from "next/link";

import { Art } from "@/components/art";
import { api, data } from "@/lib/api";
import { spendLabel } from "@/lib/workflows";
import {
  activityLabel,
  agentArt,
  type AgentSummary,
  agentDoes,
  agentName,
  departmentName,
  departmentTerm,
  VERSION_STATUS,
} from "@/lib/workforce";
import { brandTimeZone } from "@/lib/brand-time";
import { pauseStatus } from "@/lib/pauses";
import { dateTime } from "@/lib/when";

/** One AI helper as a tile: its picture, what it does, and what it did lately. */
function AgentTile({
  agent,
  href,
  team,
  when,
  lead = false,
  stopped = false,
}: {
  agent: AgentSummary;
  href: string;
  /** Shows a moment on the brand's own clock. */
  when: (iso: string) => string;
  team: React.ReactNode;
  lead?: boolean;
  /** The brand or organization is paused: nobody acts, whatever their own status. */
  stopped?: boolean;
}) {
  const name = agentName(agent.id);
  const on = agent.status === "active" && !stopped;
  return (
    <li aria-label={name} className={`tile tile-link group ${lead ? "tile-lead" : ""}`}>
      <div className="flex items-start justify-between gap-3">
        <span className="tile-art">
          <Art name={agentArt(agent.id)} size={56} />
        </span>
        <span className="tile-status">
          <span className={`tile-dot ${on ? "tile-dot-on" : ""}`} aria-hidden="true" />
          {stopped && agent.status === "active" ? "Paused" : VERSION_STATUS[agent.status].label}
        </span>
      </div>
      <p className="mt-4 text-[0.75rem] font-medium uppercase tracking-wider text-fg-muted">{team}</p>
      <Link className="tile-title after:absolute after:inset-0 after:rounded-[inherit]" href={href}>
        {name}
      </Link>
      <p className="mt-1.5 text-[0.8438rem] leading-relaxed text-fg-muted">{agentDoes(agent.id, agent.role)}</p>
      <p className="mt-auto pt-4 text-[0.8125rem]">
        {activityLabel(agent.activity)}
        {agent.activity.executions > 0 ? ` · ${spendLabel(agent.activity.cost_nanos)}` : ""}
        {agent.activity.last_run_at ? ` · last ${when(agent.activity.last_run_at)}` : ""}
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
  const [view, pauses] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents", {
        params: { path: { org_id: org, brand_id: brand }, query: { days: 30 } },
      })
      .then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/governance/pauses", { params: { path: { org_id: org } } }).then((r) => data(r, base)),
  ]);
  // A pause over the brand stops every helper: the tiles must not say they are at work.
  const paused = pauseStatus(pauses, brand);
  const stopped = paused.tone === "danger";
  const all = [...view.cmo, ...view.departments.flatMap((d) => d.agents)];
  const active = all.filter((a) => a.status === "active").length;
  const runs = all.reduce((n, a) => n + a.activity.executions, 0);
  const spend: Record<string, number> = {};
  for (const a of all) {
    for (const [currency, nanos] of Object.entries(a.activity.cost_nanos))
      spend[currency] = (spend[currency] ?? 0) + nanos;
  }
  const href = (id: string) => `${base}/${encodeURIComponent(id)}`;
  const staffed = view.departments.filter((d) => d.agents.length > 0);
  const unstaffed = view.departments.filter((d) => d.agents.length === 0);
  const team = (key: string, code: string) =>
    departmentTerm(key) ? (
      <Term term={departmentTerm(key)!} explanation={`What marketers call this department (${code}).`}>
        {departmentName(key)}
      </Term>
    ) : (
      departmentName(key)
    );

  return (
    <div className="flex flex-col gap-8">
      <header className="mos-glass flex flex-wrap items-center gap-7 p-6 sm:p-8">
        <Art name="ai-team" size={112} eager className="art-float shrink-0" />
        {/* basis-64: on a phone the words go under the picture instead of squeezing beside it. */}
        <div className="min-w-0 flex-1 basis-64">
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">AI team</h1>
          <p className="mt-2 max-w-2xl text-[0.9375rem] leading-relaxed text-fg-muted">
            Your marketing department, switched on. They read, plan and draft. Nothing goes out until it passes your
            pauses, AI permissions and rules.
          </p>
          {/* Plain figures, not boxes inside the header's glass (owner rule: no box in a box). */}
          <section aria-label="Summary" className="mt-6">
            <dl className="flex flex-wrap gap-x-8 gap-y-3">
              <div className="min-w-0">
                <dt className="glass-stat-label">AI helpers in use</dt>
                <dd className="glass-stat-value">{active}</dd>
              </div>
              <div className="min-w-0">
                <dt className="glass-stat-label">Runs, last {view.days} days</dt>
                <dd className="glass-stat-value">{runs}</dd>
              </div>
              <div className="min-w-0">
                <dt className="glass-stat-label">AI cost, last {view.days} days</dt>
                <dd className="glass-stat-value wrap-anywhere">{spendLabel(spend)}</dd>
              </div>
            </dl>
          </section>
        </div>
      </header>

      {stopped ? (
        <InlineAlert tone="warning" title={`${paused.label}. Your AI helpers do nothing new until the pause is lifted.`}>
          <Link className="font-medium underline" href={`/o/${org}/b/${brand}/pauses`}>
            Open Pause
          </Link>
        </InlineAlert>
      ) : null}

      {/* One grid of tiles. Each department stays a named region for screen readers, but
          lays its tiles straight into the grid (display: contents). */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
        <section role="region" aria-label="AI CMO" className="contents">
          <h2 className="sr-only">AI CMO</h2>
          {view.cmo.length === 0 ? (
            <p className="tile text-sm text-fg-muted">No AI helpers here yet.</p>
          ) : (
            <ul className="contents">
              {view.cmo.map((a) => (
                <AgentTile when={when} stopped={stopped}
                  key={a.id}
                  agent={a}
                  href={href(a.id)}
                  lead
                  team={
                    <Term
                      term="CMO (chief marketing officer)"
                      explanation="The head of marketing: here, the AI that plans the work and hands it out."
                    >
                      AI CMO
                    </Term>
                  }
                />
              ))}
            </ul>
          )}
        </section>
        {staffed.map((d) => (
          <section key={d.key} role="region" aria-label={departmentName(d.key)} className="contents">
            <h2 className="sr-only">{departmentName(d.key)}</h2>
            <ul className="contents">
              {d.agents.map((a) => (
                <AgentTile when={when} stopped={stopped} key={a.id} agent={a} href={href(a.id)} team={team(d.key, d.code)} />
              ))}
            </ul>
          </section>
        ))}
      </div>

      {unstaffed.length ? (
        <div>
          <h2 className="mb-3 text-[0.9375rem] font-semibold">No AI helper of its own</h2>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
            {unstaffed.map((d) => (
              <section key={d.key} role="region" aria-label={departmentName(d.key)} className="tile tile-quiet">
                <span className="tile-art tile-art-quiet">
                  <Art name="users" size={40} />
                </span>
                <h3 className="mt-3 font-medium">{team(d.key, d.code)}</h3>
                <p className="mt-1 text-[0.8125rem] text-fg-muted">
                  {d.key === "governance"
                    ? "No AI helpers here: these controls are always yours."
                    : "No AI helpers here yet. People do this work, or helpers in other departments prepare it, and it follows your AI permissions and pauses."}
                </p>
              </section>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
