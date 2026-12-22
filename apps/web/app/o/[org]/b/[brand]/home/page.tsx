import { Badge, Button, Card, Disclosure, EmptyState, FadeIn, InlineAlert, PageHeader, Term } from "@mos/ui";
import { ArrowRight, CircleCheck } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Art } from "@/components/art";
import { FlowMap } from "@/components/flow-map";
import { GlossaryTerm } from "@/components/glossary-term";
import { MetricValue } from "@/components/metric-value";
import { RefreshWebsite } from "@/components/website-scan";
import { api, data } from "@/lib/api";
import { kpiName } from "@/lib/kpi-names";
import type { ArtName } from "@/lib/art";
import { decisionHref, decisionKind, decisionTitle, mayDecide, requestExcerpt, waitingTile } from "@/lib/approvals";
import { attentionItems } from "@/lib/attention";
import { plainReason } from "@/lib/comparisons";
import { coverage, decisionNote, decisionOf, monthOf, type SetupStep, setupSteps, setupSummary } from "@/lib/home";
import { withDecimals } from "@/lib/metrics";
import { targetValue } from "@/lib/objectives";
import { PUBLISHING_ROLES } from "@/lib/publishing";
import { actionName } from "@/lib/names";
import { flowRows, homeRows } from "@/lib/how-it-works";
import { pauseStatus } from "@/lib/pauses";
import { dayLabel } from "@/lib/periods";
import { changeLines, scanState } from "@/lib/website-scan";
import { requesterLabel } from "@/lib/workforce";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";

/** Approvals counted here; more reads "99+". */
const WAITING_LIMIT = 100;
/** Goals shown on the home page; the rest are one click away. */
const GOALS_SHOWN = 4;
const RECENT_SHOWN = 5;
/** Channels on the Home "How it works" card, connected ones first. */
const FLOW_SHOWN = 4;


function Tile({
  label,
  art,
  children,
  footer,
  region,
}: {
  label: string;
  art: ArtName;
  children: ReactNode;
  footer: ReactNode;
  region: string;
}) {
  return (
    <Card
      role="region"
      aria-label={region}
      className="flex flex-col gap-3 transition-[box-shadow,translate] duration-200 ease-soft hover:-translate-y-0.5 hover:shadow-md"
    >
      <p className="flex items-center gap-2.5 text-[13px] font-medium text-fg-muted">
        <Art name={art} size={48} eager className="size-12 drop-shadow-md" />
        {label}
      </p>
      <div className="flex-1">{children}</div>
      <div className="text-sm">{footer}</div>
    </Card>
  );
}

function More({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link className="group inline-flex items-center gap-1 font-medium text-accent hover:text-accent-strong" href={href}>
      {children}
      <ArrowRight aria-hidden="true" className="size-4 transition-transform duration-150 group-hover:translate-x-0.5" />
    </Link>
  );
}

export default async function BrandHome({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/home`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const orgPath = { params: { path: { org_id: org } } };
  const [
    organization,
    profile,
    guidelines,
    objectives,
    weights,
    documents,
    facts,
    publications,
    accounts,
    comments,
    spend,
    stops,
    pauses,
    kpis,
  ] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}", orgPath).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/guidelines", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objective-weights", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/facts", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/comments/waiting", path).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/spend-checks", {
        params: { ...path.params, query: { alerts: "open", limit: 20 } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/budget-stops", {
        params: { path: { org_id: org }, query: { brand_id: brand, open: true, limit: 20 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/governance/pauses", orgPath).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", path).then((r) => data(r)),
  ]);
  // Summaries that point elsewhere: a failure shows "could not be read" rather than failing the page.
  const [waiting, recent, team, siteReads, scan, me, kinds, decisions] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals", {
        params: { ...path.params, query: { status: "pending", limit: WAITING_LIMIT } },
      })
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/action-requests", {
        // The AI's own requests, filtered on the server: people's requests never push them out (r1-N1).
        params: { ...path.params, query: { requester_type: "agent", limit: RECENT_SHOWN } },
      })
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents", { params: { ...path.params, query: { days: 7 } } })
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads", { params: { ...path.params, query: { limit: 1 } } })
      .then((r) => r.data ?? [])
      .catch(() => []),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/brand-scans/latest", path)
      .then((r) => r.data ?? null)
      .catch(() => null),
    // Who may decide approvals here, so the tile says "waiting for you" only to them.
    client
      .GET("/api/v1/me")
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-task-kinds", path)
      .then((r) => r.data ?? [])
      .catch(() => []),
    // Briefs, versions, strategies and month plans that wait for a person's yes in the
    // Studio and in planning: counted with the requests, so "All clear" means nothing waits.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/waiting-decisions", path)
      .then((r) => r.data ?? null)
      .catch(() => null),
  ]);
  const role = me?.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  // Posts that wait for a person to post them by hand wait for whoever may post.
  const handPosts = PUBLISHING_ROLES.includes(role)
    ? publications.filter((p) => p.status === "awaiting_person").length
    : 0;
  const tile =
    waiting && decisions
      ? waitingTile(waiting, mayDecide(role, kinds), me?.id ?? null, { decisions, handPosts })
      : null;
  const site = scanState(siteReads[0] ?? null, scan);
  const siteChanges = changeLines(scan?.changes ?? null);

  const attention = attentionItems(publications, accounts, base, comments, spend, stops);
  const steps = setupSteps({
    profile,
    guidelines,
    objectives,
    weights,
    readyDocuments: documents.filter((d) => d.status === "ready").length,
    confirmedFacts: facts.confirmed.length,
  });
  const done = steps.filter((s) => s.done).length;
  const status = pauseStatus(pauses, brand);
  const running = status.tone === "neutral";
  const realm = organization.data_realm === "demo" ? "demo" : "live";
  const month = monthOf(new Date(), zone);
  const kpiByKey = new Map(kpis.map((k) => [k.key, k]));

  // Each active goal's main target, with the number so far this month (never computed here).
  const goals = objectives.filter((o) => o.status === "active");
  const shownGoals = await Promise.all(
    goals.slice(0, GOALS_SHOWN).map(async (o) => {
      const target = (o.targets ?? []).find((t) => t.is_primary) ?? o.targets?.[0];
      const point = target
        ? await client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/series", {
              params: {
                ...path.params,
                query: {
                  kpi: target.kpi_key,
                  granularity: "month",
                  period_start: month.start,
                  period_end: month.end,
                  realm,
                },
              },
            })
            .then((r) => r.data?.points[0] ?? null)
            .catch(() => null)
        : undefined;
      return { goal: o, target, point };
    }),
  );
  const agents = team ? [...team.cmo, ...team.departments.flatMap((d) => d.agents)] : [];
  const runs = agents.reduce((n, a) => n + a.activity.executions, 0);
  const lastRun = agents
    .map((a) => a.activity.last_run_at)
    .filter((t): t is string => t !== null)
    .sort()
    .at(-1);

  return (
    <>
      <PageHeader title="Home" description={setupSummary(steps, (recent?.length ?? 0) > 0)} />
      <div className="flex flex-col gap-6">
        {pauses.global_pause ? (
          <InlineAlert tone="danger" title="The platform operator has paused every organization.">
            Nothing new starts until they resume it.
          </InlineAlert>
        ) : null}

        {profile === null ? (
          <Card
            role="region"
            aria-label="Get started"
            className="flex flex-col items-start gap-5 overflow-hidden bg-linear-to-br from-accent-soft via-surface to-surface sm:flex-row sm:items-center"
          >
            <Art name="ai-team" size={112} eager className="art-float size-24 shrink-0 drop-shadow-lg sm:size-28" />
            <div className="min-w-0 flex-1">
              <h2 className="text-lg font-semibold">Meet your AI marketing team</h2>
              <p className="mt-1 max-w-xl text-sm text-fg-muted">
                Tell it what you sell, what you want and who you&apos;re up against. Five minutes, saved as you go. Then
                it gets to work.
              </p>
            </div>
            <Button asChild>
              <Link href={`${base}/setup`}>
                Start the guided setup
                <ArrowRight aria-hidden="true" />
              </Link>
            </Button>
          </Card>
        ) : null}

        <FadeIn className="grid gap-4 md:grid-cols-3">
          <Tile
            region={tile?.label ?? "Waiting for you"}
            label={tile?.label ?? "Waiting for you"}
            art="inbox"
            footer={<More href={`${base}/approvals`}>{tile?.total ? "Review approvals" : "Open approvals"}</More>}
          >
            {tile === null ? (
              <p className="text-sm text-fg-muted">The approvals could not be read just now.</p>
            ) : tile.total === 0 ? (
              <>
                <p className="flex items-center gap-2 text-sm">
                  <CircleCheck aria-hidden="true" className="size-4 text-success" />
                  All clear. Nothing needs you right now.
                </p>
                {tile.others > 0 ? (
                  <p className="mt-1 text-[13px] text-fg-muted">
                    {tile.others === 1 ? "1 of yours waits" : `${tile.others} of yours wait`} for someone else on your
                    team.
                  </p>
                ) : null}
              </>
            ) : (
              <>
                <p className="text-3xl font-semibold tabular-nums">
                  {(waiting?.length ?? 0) >= WAITING_LIMIT ? `${WAITING_LIMIT - 1}+` : tile.total}
                </p>
                <p className="text-[13px] text-fg-muted">{tile.note}</p>
                <ul className="mt-2 flex flex-col gap-1 text-[13px]">
                  {tile.shown.slice(0, 3).map((a) => {
                    const words = requestExcerpt(a.action_request.payload, 32);
                    return (
                      <li key={a.id} className="truncate">
                        {actionName(a.action_request.action_type)}
                        {words ? <span className="text-fg-muted">: “{words}”</span> : null}
                      </li>
                    );
                  })}
                  {tile.decisions.slice(0, Math.max(0, 3 - tile.shown.length)).map((w) => (
                    <li key={w.id} className="truncate">
                      <Link className="hover:underline" href={decisionHref(w, base)}>
                        {decisionKind(w)}
                        {decisionTitle(w) ? <span className="text-fg-muted">: “{decisionTitle(w)}”</span> : null}
                      </Link>
                    </li>
                  ))}
                  {tile.shown.length + tile.decisions.length > 3 ? (
                    <li className="text-fg-muted">
                      And {tile.shown.length + tile.decisions.length - 3} more to approve.
                    </li>
                  ) : null}
                  {tile.handPosts > 0 ? (
                    <li>
                      <Link className="hover:underline" href={`${base}/studio/publishing`}>
                        {tile.handPosts === 1 ? "1 post waits" : `${tile.handPosts} posts wait`} for you to post it by hand
                      </Link>
                    </li>
                  ) : null}
                </ul>
                {tile.team > 0 ? (
                  <p className="mt-1 text-[13px] text-fg-muted">
                    {tile.team === 1 ? "1 request waits" : `${tile.team} requests wait`} for an approver.
                  </p>
                ) : null}
                {tile.others > 0 ? (
                  <p className="mt-1 text-[13px] text-fg-muted">
                    And {tile.others} of yours {tile.others === 1 ? "waits" : "wait"} for someone else.
                  </p>
                ) : null}
              </>
            )}
          </Tile>
          <Tile
            region="AI status"
            label="AI status"
            art="bot"
            footer={<More href={`${base}/pauses`}>{running ? "Pause the AI" : "See what is paused"}</More>}
          >
            <Badge tone={status.tone === "neutral" ? "success" : status.tone}>{status.label}</Badge>
            <p className="mt-2 text-[13px] text-fg-muted">
              {running
                ? "Your AI team is at work, inside the permissions and rules you set."
                : "Nothing new starts where it is paused, whether the AI or a person asks."}
            </p>
          </Tile>
          <Tile
            region="Setup"
            label="Setup"
            art="sprout"
            footer={
              done === steps.length ? (
                <More href={`${base}/objectives`}>See your goals</More>
              ) : profile === null ? (
                <More href={`${base}/setup`}>Start the guided setup</More>
              ) : (
                // The steps counted here are the "Brand setup" list further down this page, not
                // the guided setup's own steps, so the link goes to that list.
                <More href="#setup">See what&apos;s left</More>
              )
            }
          >
            <p className="text-3xl font-semibold tabular-nums">
              {done}
              <span className="text-lg text-fg-muted"> of {steps.length}</span>
            </p>
            <p className="text-[13px] text-fg-muted">steps done</p>
            <div
              className="mt-3 h-1.5 overflow-hidden rounded-full bg-fg/8"
              role="progressbar"
              aria-label="Setup steps done"
              aria-valuemin={0}
              aria-valuemax={steps.length}
              aria-valuenow={done}
            >
              <div
                className="h-full rounded-full bg-accent transition-[width] duration-200 ease-soft"
                style={{ width: `${(done / steps.length) * 100}%` }}
              />
            </div>
          </Tile>
        </FadeIn>

        <Card role="region" aria-label="Your website" className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm">
            <h2 className="font-medium">Your website</h2>
            {site === "none" ? (
              <p className="text-fg-muted">Read your website to fill in your colours, fonts, logo and products in one go.</p>
            ) : site === "reading" ? (
              <p className="text-fg-muted">Reading {siteReads[0]?.domain}…</p>
            ) : site === "failed" ? (
              <p className="text-fg-muted">We couldn&apos;t read {siteReads[0]?.domain} last time.</p>
            ) : (
              <p className="text-fg-muted">
                {scan?.domain} was last read on {when(scan!.created_at)}.{" "}
                {scan?.changes ? (siteChanges.length ? `${siteChanges.length} changes since the read before.` : "Nothing changed since the read before.") : null}
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {scan && site !== "reading" ? <RefreshWebsite org={org} brand={brand} back={`${base}/home`} domain={scan.domain} /> : null}
            <More href={`${base}/setup?step=website`}>{site === "none" ? "Read my website" : "See what we found"}</More>
          </div>
        </Card>

        <FadeIn delay={0.05}>
          <Card role="region" aria-label="How it works" className="flex flex-col gap-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-medium">How it works</h2>
              <More href={`${base}/how-it-works`}>Every channel</More>
            </div>
            <FlowMap rows={homeRows(flowRows(accounts), FLOW_SHOWN)} base={base} bare />
          </Card>
        </FadeIn>

        {attention.length ? (
          <FadeIn delay={0.05}>
            <Card role="region" aria-label="Needs attention" className="border-warning/30">
              <h2 className="mb-3 font-medium">Needs attention</h2>
              <ul className="flex flex-col divide-y divide-border text-[13px]">
                {attention.map((item) => (
                  <li key={item.key} className="flex flex-wrap items-center justify-between gap-2 py-2 first:pt-0 last:pb-0">
                    <span className="flex flex-wrap items-center gap-2">
                      <Badge tone={item.tone}>{item.label}</Badge>
                      {item.text}
                    </span>
                    <Link className="font-medium text-accent hover:underline" href={item.href}>
                      Open
                    </Link>
                  </li>
                ))}
              </ul>
            </Card>
          </FadeIn>
        ) : null}

        <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
          <div className="flex flex-col gap-6">
            <FadeIn delay={0.1}>
              <Card role="region" aria-label="Goals" className="flex flex-col gap-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="font-medium">Goals</h2>
                  <span className="text-[13px] text-fg-muted">
                    {month.label} so far{realm === "demo" ? " · demo data" : ""}
                  </span>
                </div>
                {goals.length === 0 ? (
                  <EmptyState art={<Art name="target" size={96} className="size-24 drop-shadow-lg" />} title="No goals yet">
                    Tell your AI team what winning looks like, such as more bookings or lower ad costs. It plans
                    everything around that.{" "}
                    <Link className="font-medium text-accent underline" href={`${base}/objectives`}>
                      Add a goal
                    </Link>
                  </EmptyState>
                ) : (
                  <ul className="flex flex-col divide-y divide-border">
                    {shownGoals.map(({ goal, target, point }) => {
                      const kpi = target ? kpiByKey.get(target.kpi_key) : undefined;
                      const partial = point ? coverage(point) : null;
                      return (
                        <li key={goal.id} className="flex flex-wrap items-start justify-between gap-3 py-3 first:pt-0 last:pb-0">
                          <div className="min-w-0">
                            <Link
                              className="font-medium underline-offset-2 hover:underline"
                              href={`${base}/objectives/${goal.id}`}
                            >
                              {goal.name}
                            </Link>
                            <p className="text-[13px] text-fg-muted">
                              {target ? (
                                <>
                                  <GlossaryTerm id={target.kpi_key}>{kpiName(target.kpi_key, kpi?.name)}</GlossaryTerm>: aim for{" "}
                                  <span className="tabular-nums">
                                    {targetValue(target.target_value, kpi?.unit, target.currency)}
                                  </span>{" "}
                                  by {dayLabel(goal.timeframe_end)}
                                </>
                              ) : (
                                "No target yet"
                              )}
                            </p>
                          </div>
                          <div className="text-right text-sm">
                            {!target ? (
                              <Link className="text-[13px] font-medium text-accent underline" href={`${base}/objectives/${goal.id}`}>
                                Add a target
                              </Link>
                            ) : point ? (
                              <>
                                <MetricValue
                                  value={withDecimals(point.value.value, kpi?.decimals)}
                                  status={point.value.status}
                                  unit={point.value.unit}
                                  currency={point.value.currency ?? null}
                                  classification={point.value.classification}
                                  reason={point.value.reason}
                                  provisional={point.value.provisional}
                                  realm={realm}
                                />
                                <p className="text-[12px] text-fg-muted">
                                  {point.value.status !== "ok"
                                    ? plainReason(point.value.reason)
                                    : (partial ?? "This month")}
                                </p>
                              </>
                            ) : (
                              <MetricValue
                                value={null}
                                status="unavailable"
                                unit={kpi?.unit ?? ""}
                                currency={null}
                                classification="unavailable"
                                reason="The number could not be read just now"
                              />
                            )}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
                {goals.length > 0 ? (
                  <p className="text-[13px] text-fg-muted">
                    {goals.length > GOALS_SHOWN ? `${goals.length - GOALS_SHOWN} more active. ` : ""}
                    <More href={`${base}/objectives`}>All goals</More>
                    <span className="mx-2" aria-hidden="true">
                      ·
                    </span>
                    <More href={`${base}/analytics`}>Results</More>
                  </p>
                ) : null}
              </Card>
            </FadeIn>

            <FadeIn delay={0.15}>
              <Card role="region" aria-label="What the AI did lately" className="flex flex-col gap-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="font-medium">What the AI did lately</h2>
                  {team ? (
                    <span className="text-[13px] text-fg-muted">
                      {runs === 0
                        ? "No tasks in the last 7 days"
                        : `${runs} task${runs === 1 ? "" : "s"} in the last 7 days${lastRun ? `, last ${when(lastRun)}` : ""}`}
                    </span>
                  ) : null}
                </div>
                {recent === null ? (
                  <p className="text-sm text-fg-muted">The AI&apos;s recent requests could not be read just now.</p>
                ) : recent.length === 0 ? (
                  <EmptyState art={<Art name="bot" size={96} className="size-24 drop-shadow-lg" />} title={runs > 0 ? "Your AI team hasn't asked to post, send or spend yet" : "Your AI team hasn't asked to do anything yet"}>
                    When it wants to post, reply, send or change ads, you see it here with what your controls decided.
                  </EmptyState>
                ) : (
                  <ul className="flex flex-col divide-y divide-border text-sm">
                    {recent.map((r) => {
                      const decided = decisionOf(r.decision, r.reasons);
                      return (
                        <li key={r.id} className="flex flex-wrap items-start justify-between gap-2 py-2.5 first:pt-0 last:pb-0">
                          <div className="min-w-0">
                            <p className="font-medium">{actionName(r.action_type)}</p>
                            <p className="text-[13px] text-fg-muted">
                              {requesterLabel(r.requester_type, r.requester_ref)}
                              {r.channel ? ` · ${r.channel}` : ""} · {when(r.created_at)}
                            </p>
                            {r.decision === "deny" && decisionNote(r.reasons) ? (
                              <p className="text-[13px] text-fg-muted">{decisionNote(r.reasons)}</p>
                            ) : null}
                          </div>
                          <Badge tone={decided.tone}>{decided.label}</Badge>
                        </li>
                      );
                    })}
                  </ul>
                )}
                <p className="text-[13px]">
                  <More href={`${base}/workforce`}>Your AI team</More>
                </p>
              </Card>
            </FadeIn>
          </div>

          <FadeIn delay={0.2}>
            <Card role="region" aria-label="Brand setup" id="setup" className="scroll-mt-24">
              <h2 className="mb-1 font-medium">Brand setup</h2>
              <p className="mb-3 text-[13px] text-fg-muted">
                {done === steps.length
                  ? "All done, nice work. Keep these up to date as the business changes."
                  : "The AI plans only from what you confirm here."}
              </p>
              {done === steps.length ? (
                <Disclosure label="Show setup steps" openLabel="Hide setup steps">
                  <SetupList steps={steps} base={base} />
                </Disclosure>
              ) : (
                <SetupList steps={steps} base={base} />
              )}
            </Card>
          </FadeIn>
        </div>
      </div>
    </>
  );
}

function SetupList({ steps, base }: { steps: readonly SetupStep[]; base: string }) {
  return (
    <ol className="flex flex-col divide-y divide-border">
      {steps.map((step) => (
        <li key={step.key} className="flex items-center justify-between gap-4 py-3">
          <div className="min-w-0">
            <p className="text-sm font-medium">
              {step.term ? (
                <Term term={step.term.term} explanation={step.term.explanation}>
                  {step.label}
                </Term>
              ) : (
                step.label
              )}
            </p>
            <p className="text-[13px] text-fg-muted">{step.detail}</p>
          </div>
          {step.done ? (
            <Badge tone="success">Done</Badge>
          ) : (
            <Button asChild size="sm" variant="secondary">
              <Link href={`${base}/${step.segment}`} className="whitespace-nowrap">
                Start<span className="sr-only">: {step.label}</span>
              </Link>
            </Button>
          )}
        </li>
      ))}
    </ol>
  );
}
