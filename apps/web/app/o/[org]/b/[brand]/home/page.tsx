import { Badge, Button, Card, Disclosure, EmptyState, FadeIn, InlineAlert, PageHeader, Term } from "@mos/ui";
import { ArrowRight, CircleCheck } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Art } from "@/components/art";
import { FlowMap } from "@/components/flow-map";
import { GlossaryTerm } from "@/components/glossary-term";
import { MetricValue } from "@/components/metric-value";
import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { RefreshWebsite } from "@/components/website-scan";
import { readWebsite } from "@/app/o/[org]/b/[brand]/setup/actions";
import { api, data, ownRoles } from "@/lib/api";
import { kpiName } from "@/lib/kpi-names";
import type { ArtName } from "@/lib/art";
import { requestExcerpt } from "@/lib/approvals";
import { attentionItems } from "@/lib/attention";
import { coverage, decisionNote, decisionOf, firstPostDue, guidedSetup, monthOf, type NextThing, nextThings, quietWaitingLine, retryWebsite, setupSummary, unreadChecks, unreadLine, waitingCounts, waitingNote } from "@/lib/home";
import { withDecimals } from "@/lib/metrics";
import { changeKindLabel } from "@/lib/sites";
import { actionName } from "@/lib/names";
import { flowRows, homeRows } from "@/lib/how-it-works";
import { targetValue } from "@/lib/objectives";
import { domainOf, setupProgress } from "@/lib/onboarding";
import { pauseStatus } from "@/lib/pauses";
import { preferences } from "@/lib/preferences-server";
import { dayLabel } from "@/lib/periods";
import { can, rightsIn, roleIn, whoCan } from "@/lib/roles";
import { soft } from "@/lib/soft-read";
import { changeLines, readFailure, scanState } from "@/lib/website-scan";
import { requesterLabel } from "@/lib/workforce";
import { studioWaitingLine } from "@/lib/studio-review";
import { readWaiting } from "@/lib/waiting";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";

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
      className="flex min-w-0 flex-col gap-3 transition-[box-shadow,translate] duration-200 ease-soft hover:-translate-y-0.5 hover:shadow-md"
    >
      {/* A heading, so heading navigation (H) stops at each of the three top cards. */}
      <h2 className="flex items-center gap-2.5 text-[0.8125rem] font-medium text-fg-muted">
        <Art name={art} size={48} eager className="size-12 drop-shadow-md" />
        {label}
      </h2>
      <div className="min-w-0 flex-1">{children}</div>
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
    profileRead,
    guidelinesRead,
    objectives,
    weightsRead,
    documents,
    facts,
    publications,
    accounts,
    inbox,
    spend,
    stops,
    pauses,
    kpis,
    competitors,
    adAccounts,
    connectors,
    pausedCampaigns,
  ] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}", orgPath).then((r) => data(r)),
    // Only the organization is needed for the page. Every other read feeds one card, which says
    // it couldn't be loaded when its read fails (null is "not read", never zero or empty). The
    // profile, guidelines and weights may be null when not written yet, so they come wrapped.
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", path).then((r) => ({ value: data(r) }))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/guidelines", path).then((r) => ({ value: data(r) }))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", path).then((r) => data(r))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objective-weights", path).then((r) => ({ value: data(r) }))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents", path).then((r) => data(r))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/facts", path).then((r) => data(r))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", path).then((r) => data(r))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", path).then((r) => data(r))),
    // What waits in the Inbox: comments, WhatsApp messages, reviews and threads.
    soft(
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inbox", { params: { ...path.params, query: { limit: 1 } } })
        .then((r) => data(r).counts),
    ),
    soft(
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/spend-checks", {
          params: { ...path.params, query: { alerts: "open", limit: 20 } },
        })
        .then((r) => data(r)),
    ),
    soft(
      client
        .GET("/api/v1/orgs/{org_id}/budget-stops", {
          params: { path: { org_id: org }, query: { brand_id: brand, open: true, limit: 20 } },
        })
        .then((r) => data(r)),
    ),
    soft(client.GET("/api/v1/orgs/{org_id}/governance/pauses", orgPath).then((r) => data(r))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", path).then((r) => data(r))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors", path).then((r) => data(r))),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-account-details", path).then((r) => data(r))),
    soft(client.GET("/api/v1/orgs/{org_id}/connectors", orgPath).then((r) => data(r))),
    // Paused campaigns, to say which a hard budget no longer holds (they resume only by a decision).
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns", {
        params: { ...path.params, query: { status: "paused", limit: 200 } },
      })
      .then((r) => r.data ?? [])
      .catch(() => []),
  ]);
  const profile = profileRead?.value ?? null;
  // Summaries that point elsewhere: a failure shows "could not be read" rather than failing the page.
  const [recent, team, siteReads, scan, me] = await Promise.all([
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
    // Only to offer "Connect …" in the flow to those who may connect accounts.
    client
      .GET("/api/v1/me")
      .then((r) => r.data ?? null)
      .catch(() => null),
  ]);
  const rights = me ? rightsIn(me, org) : new Set<string>();
  // What waits for this person, counted as the top bar counts it (lib/waiting.ts): requests
  // they may decide, statements, Studio and planning work, posts by hand and website changes.
  const forYou = me ? await readWaiting(client, org, brand, me, rights, { informOthers: true, publications: publications ?? null }).catch(() => null) : null;
  const waiting = forYou ? forYou.approvals : null;
  const drafts = forYou ? forYou.drafts : null;
  const pending = forYou?.counts ?? waitingCounts(null, null, null, null);
  // Changing the business's details, pausing and having the website read are offered only
  // to those who may (the API refuses the others).
  const maySetUp = can(rights, "company.write");
  // Goals are added only by those who may; the others are told who does (r4-03).
  const maySetGoals = can(rights, "objectives.write");
  const goalSetters =
    maySetGoals || !me ? null : whoCan("objectives.write", { roles: await ownRoles(client, org), reader: roleIn(me, org) });
  const mayPause = can(rights, "governance.manage");
  const mayReadSite = can(rights, "brand.site_read");
  const lastRead = siteReads[0] ?? null;
  const site = scanState(lastRead, scan);
  const siteChanges = changeLines(scan?.changes ?? null);
  const retry = lastRead ? retryWebsite(profile?.content.website, lastRead.domain) : null;

  const resumable = pausedCampaigns.filter((c) => c.budget_stop === "lifted").length;
  const attention = attentionItems(publications ?? [], accounts ?? [], base, inbox ?? undefined, spend ?? [], stops ?? [], resumable);
  const unread = unreadLine(
    unreadChecks({
      "your posts": publications,
      "your connected accounts": accounts,
      "what waits in the Inbox": inbox,
      "ad spend": spend,
      "your budgets": stops,
    }),
  );
  // The guided setup's own steps and rules (lib/onboarding.ts), so Home counts what it counts.
  // Counted only when every read it needs came back (null is "not read", never zero).
  const setup =
    profileRead && objectives && competitors && adAccounts && accounts
      ? guidedSetup(setupProgress({ profile, objectives, competitors, adAccounts, accounts, scan, read: lastRead }))
      : null;
  // Someone who may decide nothing sees what waits for an approver, not "for you"; one's own
  // requests and website changes wait for someone else, unless one may approve them oneself (ADR-030).
  const tile = forYou ? { label: forYou.decides ? "Waiting for you" : "Waiting for approval", others: forYou.others } : null;
  const reviews = forYou?.reviews ?? { forYou: [], yours: 0, toFix: [] };
  const othersWait = tile?.others ?? 0;
  const fixFirst = reviews.toFix[0];
  const inboxAll = inbox?.all ?? 0;
  const inboxPerson = inbox?.needs_person ?? 0;
  const moreDrafts = Math.max(0, (drafts?.length ?? 0) - 3);
  // Any brief at all: a brand with none (and nothing scheduled) is offered its first post.
  const anyBrief = await client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", { params: { ...path.params, query: { limit: 1 } } })
    .then((r) => r.data ?? null)
    .catch(() => null);
  const firstPost = firstPostDue({
    canCreate: can(rights, "creative.write"),
    briefs: anyBrief,
    publications,
  });
  const things =
    profileRead && guidelinesRead && objectives && weightsRead && documents && facts
      ? nextThings({
          profile,
          guidelines: guidelinesRead.value,
          objectives,
          weights: weightsRead.value,
          readyDocuments: documents.filter((d) => d.status === "ready").length,
          confirmedFacts: facts.confirmed.length,
        })
      : null;
  const thingsDone = things?.every((t) => t.done) ?? false;
  // The same status as the top bar's pill, in the same language (the rest of Home is English).
  const { locale } = await preferences();
  const status = pauseStatus(pauses, brand, locale);
  const running = status.tone === "neutral";
  const realm = organization.data_realm === "demo" ? "demo" : "live";
  const month = monthOf(new Date(), zone);
  const kpiByKey = new Map((kpis ?? []).map((k) => [k.key, k]));

  // Each active goal's main target, with the number so far this month (never computed here).
  const goals = (objectives ?? []).filter((o) => o.status === "active");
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
      <PageHeader
        title="Home"
        description={
          setup
            ? setup.left > 0 && !maySetUp
              ? // Someone who can't do the setup steps is not told to do them (r4-03).
                `Your team is still setting up: ${setup.left} of ${setup.total} setup steps left. Here's what needs you today.`
              : setupSummary(setup, (recent?.length ?? 0) > 0)
            : "Here's what needs you today, and how your marketing is doing."
        }
      />
      <div className="flex flex-col gap-6">
        {pauses?.global_pause ? (
          <InlineAlert tone="danger" title="The platform operator has paused every business.">
            Nothing new starts until they resume it.
          </InlineAlert>
        ) : null}

        {setup && !setup.started && maySetUp ? (
          <Card
            role="region"
            aria-label="Get started"
            className="flex flex-col items-start gap-5 overflow-hidden bg-linear-to-br from-accent-soft via-surface to-surface sm:flex-row sm:items-center"
          >
            <Art name="ai-team" size={112} eager className="art-float size-24 shrink-0 drop-shadow-lg sm:size-28" />
            <div className="min-w-0 flex-1">
              <h2 className="text-lg font-semibold">Meet your AI marketing team</h2>
              <p className="mt-1 max-w-xl text-sm text-fg-muted">
                Tell it what you sell, what you want and who you&apos;re up against. About 3 minutes, saved as you go.
                Then it gets to work.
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

        <FadeIn className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-3">
          <Tile
            region={tile?.label ?? "Waiting for you"}
            label={tile?.label ?? "Waiting for you"}
            art="inbox"
            footer={
              pending.total > 0 && !pending.approvals && !pending.drafts && !pending.changes ? (
                <More href={`${base}/claims`}>Review statements</More>
              ) : pending.drafts && !pending.approvals ? (
                <More href={`${base}/approvals`}>See what waits for you</More>
              ) : (
                <More href={`${base}/approvals`}>{pending.approvals ? "Review approvals" : "Open approvals"}</More>
              )
            }
          >
            {pending.total === 0 &&
            (pending.approvals === null || pending.statements === null || pending.drafts === null || pending.changes === null) ? (
              <p className="text-sm text-fg-muted">What is waiting for you could not be read just now.</p>
            ) : pending.total === 0 && attention.length > 0 ? (
              <p className="text-sm">
                <Link className="text-accent hover:underline" href="#needs-attention">
                  {quietWaitingLine(attention.length)}
                </Link>
              </p>
            ) : pending.total === 0 ? (
              <>
                {inboxAll === 0 ? (
                  <p className="flex items-center gap-2 text-sm">
                    <CircleCheck aria-hidden="true" className="size-4 text-success" />
                    {quietWaitingLine(0)}
                  </p>
                ) : (
                  <p className="text-sm">Nothing waits for your approval.</p>
                )}
                {othersWait > 0 ? (
                  <p className="mt-1 text-[0.8125rem] text-fg-muted">
                    {othersWait === 1 ? "1 request of yours waits" : `${othersWait} requests of yours wait`} for someone
                    else on your team.
                  </p>
                ) : null}
              </>
            ) : (
              <>
                <p className="text-3xl font-semibold tabular-nums">
                  {forYou?.full ? `${pending.total}+` : pending.total}
                </p>
                <p className="text-[0.8125rem] text-fg-muted">
                  {pending.changes ? waitingNote(pending.total, pending.changes) : pending.total === 1 ? "thing waits" : "things wait"}
                  {pending.changes ? "" : " for a person"}
                </p>
                <ul className="mt-2 flex flex-col gap-1 text-[0.8125rem]">
                  {reviews.forYou.slice(0, 3).map((r) => (
                    <li key={r.change.id} className="truncate">
                      <Link className="hover:underline" href={`${base}/website/${r.site.id}/changes/${r.change.id}`}>
                        {changeKindLabel(r.change)} of {r.change.path}
                        <span className="text-fg-muted"> ({r.site.name})</span>
                      </Link>
                    </li>
                  ))}
                  {(waiting ?? []).slice(0, 3).map((a) => {
                    // Its first words, so three "Publish content" requests can be told apart.
                    const words = requestExcerpt(a.action_request.payload, 32);
                    return (
                      <li key={a.id} className="truncate">
                        <Link className="hover:underline" href={`${base}/approvals/${a.id}`}>
                          {actionName(a.action_request.action_type)}
                          {words ? <span className="text-fg-muted">: “{words}”</span> : null}
                        </Link>
                      </li>
                    );
                  })}
                  {(drafts ?? []).slice(0, 3).map((d) => (
                    <li key={d.id} className="truncate">
                      <Link className="text-accent hover:underline" href={d.href}>
                        {studioWaitingLine(d)}
                      </Link>
                    </li>
                  ))}
                  {moreDrafts > 0 ? (
                    <li>
                      <Link className="text-accent hover:underline" href={`${base}/approvals`}>
                        {`${moreDrafts} more waiting for you`}
                      </Link>
                    </li>
                  ) : null}
                  {pending.statements ? (
                    <li>
                      <Link className="text-accent hover:underline" href={`${base}/claims`}>
                        {pending.statements === 1
                          ? "1 statement to approve"
                          : `${pending.statements} statements to approve`}
                      </Link>
                    </li>
                  ) : null}
                </ul>
                {othersWait > 0 ? (
                  <p className="mt-1 text-[0.8125rem] text-fg-muted">
                    And {othersWait} of yours {othersWait === 1 ? "waits" : "wait"} for someone else.
                  </p>
                ) : null}
              </>
            )}
            {fixFirst ? (
              <p className="mt-2 text-[0.8125rem]">
                <Link className="text-accent hover:underline" href={`${base}/website/${fixFirst.site.id}/changes/${fixFirst.change.id}`}>
                  {reviews.toFix.length === 1
                    ? "1 website change of yours failed its checks"
                    : `${reviews.toFix.length} website changes of yours failed their checks`}
                </Link>
                : edit and check again, then it waits for a reviewer.
              </p>
            ) : null}
            {inboxAll > 0 ? (
              <p className="mt-2 text-[0.8125rem]">
                <Link className="text-accent hover:underline" href={`${base}/inbox`}>
                  {inboxAll} waiting in the Inbox
                  {inboxPerson ? `, ${inboxPerson} ${inboxPerson === 1 ? "needs" : "need"} a person` : ""}
                </Link>
              </p>
            ) : null}
          </Tile>
          <Tile
            region="AI status"
            label="AI status"
            art="bot"
            footer={<More href={`${base}/pauses`}>{running && mayPause ? "Pause the AI" : "See what is paused"}</More>}
          >
            <Badge tone={status.tone === "neutral" ? "success" : status.tone}>
              <span lang={locale}>{status.label}</span>
            </Badge>
            <p className="mt-2 text-[0.8125rem] text-fg-muted">
              {pauses === null
                ? "We couldn't check what is paused just now. Open Pauses to see it."
                : running
                  ? "Your AI team is at work, inside the permissions and rules you set."
                  : "Nothing new starts where it is paused, whether the AI or a person asks."}
            </p>
            {pauses?.pauses.some((p) => p.scope_type === "org") ? null : (
              <p className="mt-2 text-[0.8125rem] text-fg-muted">
                Something going wrong?{" "}
                <Link className="text-accent hover:underline" href={`/o/${org}/stop`}>
                  Emergency stop
                </Link>
                : anyone in the team can stop everything at once.
              </p>
            )}
          </Tile>
          <Tile
            region="Setup"
            label="Setup"
            art="sprout"
            footer={
              setup === null ? (
                <More href={`${base}/setup`}>Open setup</More>
              ) : setup.left === 0 || !maySetUp ? (
                <More href={`${base}/setup?step=done`}>See your setup</More>
              ) : (
                <More href={`${base}/setup`}>{!setup.started ? "Start the guided setup" : "Continue the guided setup"}</More>
              )
            }
          >
            {setup === null ? (
              <p className="text-sm text-fg-muted">Your setup steps couldn&apos;t be loaded just now.</p>
            ) : (
              <>
            <p className="text-3xl font-semibold tabular-nums">
              {setup.done}
              <span className="text-lg text-fg-muted"> of {setup.total}</span>
            </p>
            <p className="text-[0.8125rem] text-fg-muted">setup steps done</p>
            <div
              className="mt-3 h-1.5 overflow-hidden rounded-full bg-fg/8"
              role="progressbar"
              aria-label="Setup steps done"
              aria-valuemin={0}
              aria-valuemax={setup.total}
              aria-valuenow={setup.done}
            >
              <div
                className="h-full rounded-full bg-accent transition-[width] duration-200 ease-soft"
                style={{ width: `${(setup.done / setup.total) * 100}%` }}
              />
            </div>
              </>
            )}
          </Tile>
        </FadeIn>

        {firstPost ? (
          <Card
            role="region"
            aria-label="Make your first post"
            className="flex flex-col items-start gap-5 overflow-hidden bg-linear-to-br from-accent-soft via-surface to-surface sm:flex-row sm:items-center"
          >
            <Art name="megaphone" size={112} eager className="art-float size-24 shrink-0 drop-shadow-lg sm:size-28" />
            <div className="min-w-0 flex-1">
              <h2 className="text-lg font-semibold">Make your first post</h2>
              <p className="mt-1 max-w-xl text-sm text-fg-muted">
                Say what you want to share and add a photo if you like. Your AI team writes it and checks it, and you
                approve it before anything goes out.
                {goals.length === 0 ? " You'll add a goal first, so the post works toward something." : ""}
              </p>
            </div>
            <Button asChild>
              <Link href={`${base}/studio#make-a-post`}>
                Make a post
                <ArrowRight aria-hidden="true" />
              </Link>
            </Button>
          </Card>
        ) : null}

        <Card role="region" aria-label="Your website" className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm">
            <h2 className="font-medium">Your website</h2>
            {site === "none" && !maySetUp ? (
              <p className="text-fg-muted">Your website has not been read yet.</p>
            ) : site === "none" ? (
              <p className="text-fg-muted">Read your website to fill in your colours, fonts, logo and products in one go.</p>
            ) : site === "reading" ? (
              <p className="text-fg-muted">Reading {lastRead?.domain}…</p>
            ) : site === "failed" ? (
              <p className="text-fg-muted">
                We tried to read {lastRead?.domain}. {readFailure(lastRead?.reason ?? null)}
              </p>
            ) : site === "unreadable" ? (
              <p className="text-fg-muted">
                We read {scan?.domain} on {when(scan!.created_at)} but couldn&apos;t pick out your colours, fonts or logo.
              </p>
            ) : (
              <p className="text-fg-muted">
                {scan?.domain} was last read on {when(scan!.created_at)}.{" "}
                {scan?.changes ? (siteChanges.length ? `${siteChanges.length} changes since the read before.` : "Nothing changed since the read before.") : null}
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {site === "reading" ? <PollRefresh seconds={10} /> : null}
            {!mayReadSite && (site === "failed" || (scan && site !== "reading")) ? (
              <span className="text-[0.8125rem] text-fg-muted">Your Super Admin can have it read again.</span>
            ) : site === "failed" && retry ? (
              <ActionForm
                action={readWebsite.bind(null, org, brand, `${base}/home`)}
                submitLabel={retry.changed ? `Read ${domainOf(retry.website) ?? retry.website}` : "Try again"}
                pendingLabel="Starting…"
                variant="secondary"
                className="flex items-center gap-2"
              >
                <input type="hidden" name="website" value={retry.website} />
                <input type="hidden" name="confirm_website" value="on" />
              </ActionForm>
            ) : scan && site !== "reading" ? (
              <RefreshWebsite org={org} brand={brand} back={`${base}/home`} domain={scan.domain} />
            ) : null}
            {maySetUp ? (
              <More href={`${base}/setup?step=website`}>
                {site === "none"
                  ? "Read my website"
                  : site === "reading"
                    ? "See progress"
                    : site === "failed" || site === "unreadable"
                      ? "Use a different address"
                      : "See what we found"}
              </More>
            ) : null}
          </div>
        </Card>

        <FadeIn delay={0.05}>
          <Card role="region" aria-label="How it works" className="flex flex-col gap-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-medium">How it works</h2>
              <More href={`${base}/how-it-works`}>Every channel</More>
            </div>
            {accounts === null ? (
              <p className="text-sm text-fg-muted">Your connected accounts couldn&apos;t be loaded just now.</p>
            ) : (
              <FlowMap
                rows={homeRows(flowRows(accounts, connectors ?? undefined), FLOW_SHOWN)}
                base={base}
                bare
                canConnect={me ? can(rightsIn(me, org), "integrations.manage") : false}
              />
            )}
          </Card>
        </FadeIn>

        {attention.length || unread ? (
          <FadeIn delay={0.05}>
            <Card role="region" aria-label="Needs attention" id="needs-attention" className="scroll-mt-24 border-warning/30">
              <h2 className="mb-3 font-medium">Needs attention</h2>
              {unread ? <p className="mb-3 text-[0.8125rem] text-fg-muted">{unread}</p> : null}
              <ul className="flex flex-col divide-y divide-border text-[0.8125rem]">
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
                  <span className="text-[0.8125rem] text-fg-muted">
                    {month.label} so far{realm === "demo" ? " · demo data" : ""}
                  </span>
                </div>
                {objectives === null ? (
                  <p className="text-sm text-fg-muted">Your goals couldn&apos;t be loaded just now.</p>
                ) : goals.length === 0 ? (
                  <EmptyState art={<Art name="target" size={96} className="size-24 drop-shadow-lg" />} title="No goals yet">
                    {maySetGoals ? (
                      <>
                        Tell your AI team what winning looks like, such as more bookings or lower ad costs. It plans
                        everything around that.{" "}
                        <Link className="font-medium text-accent underline" href={`${base}/objectives`}>
                          Add a goal
                        </Link>
                      </>
                    ) : (
                      <>{goalSetters ?? "People whose role allows it"} add them. Your AI team plans everything around them.</>
                    )}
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
                            <p className="text-[0.8125rem] text-fg-muted">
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
                              <Link className="text-[0.8125rem] font-medium text-accent underline" href={`${base}/objectives/${goal.id}`}>
                                Add a target<span className="sr-only"> for {goal.name}</span>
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
                                {/* An unavailable number already says why, in plain words, on its own label. */}
                                {point.value.status === "ok" ? (
                                  <p className="text-[0.75rem] text-fg-muted">{partial ?? "This month"}</p>
                                ) : null}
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
                  <p className="text-[0.8125rem] text-fg-muted">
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
                    <span className="text-[0.8125rem] text-fg-muted">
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
                            <p className="text-[0.8125rem] text-fg-muted">
                              {requesterLabel(r.requester_type, r.requester_ref)}
                              {r.channel ? ` · ${r.channel}` : ""} · {when(r.created_at)}
                            </p>
                            {r.decision === "deny" && decisionNote(r.reasons) ? (
                              <p className="text-[0.8125rem] text-fg-muted">{decisionNote(r.reasons)}</p>
                            ) : null}
                          </div>
                          <Badge tone={decided.tone}>{decided.label}</Badge>
                        </li>
                      );
                    })}
                  </ul>
                )}
                <p className="text-[0.8125rem]">
                  <More href={`${base}/workforce`}>Your AI team</More>
                </p>
              </Card>
            </FadeIn>
          </div>

          <FadeIn delay={0.2}>
            <Card role="region" aria-label="Help your AI plan" id="next" className="scroll-mt-24">
              <h2 className="mb-1 font-medium">Help your AI plan</h2>
              <p className="mb-3 text-[0.8125rem] text-fg-muted">
                {thingsDone
                  ? "All done, nice work. Keep these up to date as the business changes."
                  : "The AI plans only from what you confirm. These make its plans better."}
              </p>
              {things === null ? (
                <p className="text-[0.8125rem] text-fg-muted">This list couldn&apos;t be loaded just now.</p>
              ) : thingsDone ? (
                <Disclosure label="Show the list" openLabel="Hide the list">
                  <NextList things={things} base={base} />
                </Disclosure>
              ) : (
                <NextList things={things} base={base} />
              )}
            </Card>
          </FadeIn>
        </div>
      </div>
    </>
  );
}

function NextList({ things, base }: { things: readonly NextThing[]; base: string }) {
  return (
    <ol className="flex flex-col divide-y divide-border">
      {things.map((thing) => (
        <li key={thing.key} className="flex items-center justify-between gap-4 py-3">
          <div className="min-w-0">
            <p className="text-sm font-medium">
              {thing.term ? (
                <Term term={thing.term.term} explanation={thing.term.explanation}>
                  {thing.label}
                </Term>
              ) : (
                thing.label
              )}
            </p>
            <p className="text-[0.8125rem] text-fg-muted">{thing.detail}</p>
          </div>
          {thing.done ? (
            <Badge tone="success">Done</Badge>
          ) : (
            <Button asChild size="sm" variant="secondary">
              <Link href={`${base}/${thing.segment}`} className="whitespace-nowrap">
                {thing.started ? "Continue" : "Start"}
                <span className="sr-only">: {thing.label}</span>
              </Link>
            </Button>
          )}
        </li>
      ))}
    </ol>
  );
}
