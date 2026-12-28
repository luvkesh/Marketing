import { Badge, Field, InlineAlert, Input } from "@mos/ui";
import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelIcon } from "@/components/channel-icon";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import {
  closedMessage,
  decidedMessage,
  ownRequest,
  requestExcerpt,
  timeLeft,
} from "@/lib/approvals";
import { type ArtName } from "@/lib/art";
import { brandTimeZone } from "@/lib/brand-time";
import {
  DAILY_LINE,
  DAILY_NAME,
  type DailyNumber,
  type Envelope,
  WAITING_SHOWN,
  anyNumber,
  approvableHere,
  changeWords,
  leadHeadline,
  longDate,
  realmOf,
  shortDate,
  split,
} from "@/lib/daily";
import { channelName } from "@/lib/integrations";
import { kpiName } from "@/lib/kpi-names";
import { actionName } from "@/lib/names";
import { count } from "@/lib/numbers";
import { can, rightsIn } from "@/lib/roles";
import { MORNING_TIME, myMorning } from "@/lib/scheduled-tasks";
import { soft } from "@/lib/soft-read";
import { sparkPaths } from "@/lib/spark-line";
import { trendKind } from "@/lib/trend-pages";
import { readWaiting } from "@/lib/waiting";
import { dateTime, zoneName } from "@/lib/when";

import { decideApproval } from "../approvals/actions";
import { emailMeTheDailyGrow } from "./actions";

const TRENDS_SHOWN = 3;
const DELTA = {
  up: "success",
  down: "danger",
  flat: undefined,
  none: undefined,
} as const;
const TREND_DAYS = 14;

/** A panel of the page: a small kicker, its title, what it holds, and a link to more. */
function Panel({
  id,
  kicker,
  head,
  art,
  count,
  children,
  more,
  wide = false,
}: {
  id: string;
  kicker: string;
  head: string;
  art?: ArtName;
  count?: ReactNode;
  children?: ReactNode;
  more?: { href: string; label: string };
  wide?: boolean;
}) {
  return (
    <section
      id={id}
      className="mos-panel scroll-mt-20"
      aria-labelledby={`${id}-head`}
      data-wide={wide ? "" : undefined}
    >
      <div className="mos-panel-head">
        <div className="flex min-w-0 items-center gap-3">
          {art ? <Art name={art} size={36} /> : null}
          <div className="min-w-0">
            <span className="mos-story-kicker">{kicker}</span>
            <h2 id={`${id}-head`} className="mos-panel-title">
              {head}
            </h2>
          </div>
        </div>
        {count ? <span className="mos-panel-count">{count}</span> : null}
      </div>
      {children}
      {more ? (
        <Link
          className="mt-auto text-sm font-medium text-accent hover:text-accent-strong"
          href={more.href}
        >
          {more.label} ›
        </Link>
      ) : null}
    </section>
  );
}

/** A section with nothing in it today, as one short row of the "quiet" panel. */
function QuietRow({
  id,
  kicker,
  head,
  body,
  art,
  more,
}: {
  id: string;
  kicker: string;
  head: string;
  body: string;
  art: ArtName;
  more: { href: string; label: string };
}) {
  return (
    <section
      id={id}
      className="mos-quiet-row scroll-mt-20"
      aria-labelledby={`${id}-head`}
    >
      <Art name={art} size={32} />
      <span className="min-w-0">
        <span className="mos-story-kicker">{kicker}</span>
        <h3 id={`${id}-head`} className="mos-quiet-row-head">
          {head}
        </h3>
        <span className="mos-quiet-row-body">{body}</span>
      </span>
      <Link
        className="text-sm font-medium whitespace-nowrap text-accent hover:text-accent-strong"
        href={more.href}
      >
        {more.label} ›
      </Link>
    </section>
  );
}

/** A number; on the sample page the one label at the top says they are samples, so each
 * number leaves out its own badge (`badge`). */
function Value({ v, badge = true }: { v: Envelope; badge?: boolean }) {
  return (
    <MetricValue
      value={v.value}
      status={v.status}
      unit={v.unit}
      currency={v.currency}
      classification={v.classification}
      reason={v.reason}
      provisional={v.provisional}
      realm={badge ? v.data_realm : null}
    />
  );
}

/** One of yesterday's numbers as a big figure, with its change on the day before. */
function Figure({
  n,
  label,
  now,
  before,
  badge,
}: {
  n: DailyNumber;
  label: string;
  now: Envelope;
  /** Given when the API's change is not this number's own (an order count shares its
   * change with the orders' value): the day before's number is shown instead. */
  before?: Envelope;
  badge: boolean;
}) {
  const change = changeWords(n.change, n.higher_is_better ?? true);
  return (
    <div className="mos-figure">
      <span className="mos-figure-label">{label}</span>
      <span className="mos-figure-value">
        <Value v={now} badge={badge} />
      </span>
      {/* With no number for yesterday the "—" carries the reason; a change would only repeat it. */}
      {now.status === "ok" && before ? (
        <span className="mos-figure-foot">
          <span>
            <Value v={before} badge={false} /> the day before
          </span>
        </span>
      ) : now.status === "ok" ? (
        <span className="mos-figure-foot">
          <span className="mos-delta" data-tone={DELTA[change.tone]}>
            {change.tone === "up" ? "↑" : change.tone === "down" ? "↓" : null}{" "}
            {change.text}
          </span>
        </span>
      ) : null}
    </div>
  );
}

/**
 * The morning page, "The Daily Grow" (owner, 2026-12-28: "Morning page (Can be called the
 * newspaper)"). One page each morning: the first thing to do, what waits for you (low-risk
 * requests can be approved right here), yesterday's numbers against the day before, where
 * yesterday's sales came from, yesterday's posts, what is trending and today's calendar.
 * Numbers come from `daily@1` (lib/daily.ts); a section whose data could not be read says
 * so, and nothing is ever shown as zero for want of a number.
 */
export default async function DailyGrow({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ sample?: string; decided?: string; closed?: string; email?: string }>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const realm = realmOf(query.sample);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/daily`);
  const path = { org_id: org, brand_id: brand };
  const [me, zone, page] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    brandTimeZone(org, brand),
    soft(
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/daily-page", {
          params: { path, query: { realm } },
        })
        .then(data),
    ),
  ]);
  const rights = rightsIn(me, org);
  const today = page?.today ?? null;
  const [waiting, trends, entries, kinds, tasks] = await Promise.all([
    readWaiting(client, org, brand, me, rights).catch(() => null),
    can(rights, "knowledge.read")
      ? soft(
          client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/trends", {
              params: { path, query: { status: "new", limit: TRENDS_SHOWN } },
            })
            .then(data),
        )
      : Promise.resolve(undefined),
    today
      ? soft(
          client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
              params: { path, query: { from: today, to: today } },
            })
            .then(data),
        )
      : Promise.resolve(null),
    // The morning email is a person's own schedule, offered where this site can send email.
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-task-kinds", { params: { path } }).then(data)),
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", { params: { path } }).then(data)),
  ]);
  // The last two weeks of the KPI that moved most (or the first KPI), for the lead's
  // trend line (a day with no number breaks it).
  const kpis = page ? split(page.numbers as unknown as DailyNumber[]).kpis : [];
  const firstKpi = kpis.reduce<DailyNumber | undefined>(
    (best, n) =>
      n.yesterday.status === "ok" &&
      n.change.status === "ok" &&
      (best === undefined || best.change.status !== "ok" || Math.abs(Number(n.change.value)) > Math.abs(Number(best.change.value)))
        ? n
        : best,
    kpis[0],
  );
  const trend =
    page && firstKpi
      ? await soft(
          client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/series", {
              params: {
                path,
                query: {
                  kpi: firstKpi.key.replace(/^kpi:/, ""),
                  granularity: "day",
                  period_start: daysBefore(page.day, TREND_DAYS - 1),
                  period_end: page.day,
                  realm,
                },
              },
            })
            .then(data),
        )
      : null;
  const trendValues = (trend?.points ?? []).map((p) =>
    p.value.status === "ok" && p.value.value !== null
      ? Number(p.value.value)
      : null,
  );
  const trendPaths = sparkPaths(trendValues);
  const morningKind = (kinds ?? []).find((k) => k.key === "daily_grow");
  const offerEmail = Boolean(morningKind?.available && morningKind.can_manage) && tasks !== undefined && tasks !== null;
  const morning = offerEmail ? myMorning(tasks ?? [], me.id) : null;
  const approvals = waiting?.approvals ?? null;
  const drafts = waiting?.drafts ?? null;
  const waitingTotal = waiting ? waiting.counts.total : null;
  const decided = decidedMessage(query.decided);
  const closed = closedMessage(query.closed);
  const now = new Date();
  const numbers = page ? split(page.numbers as unknown as DailyNumber[]) : null;
  const sales = page?.sales_by_channel as
    | {
        status: string;
        reason: string | null;
        by_channel: { channel: string; orders: number; sales: Envelope }[];
        unattributed: { orders: number; sales: Envelope }[];
      }
    | undefined;
  const posts = (page?.posts ?? []) as {
    publication_id: string;
    channel: string;
    topic?: string | null;
    url: string | null;
    impressions: Envelope;
  }[];
  const postSales = page?.post_sales as
    | {
        posts_with_links: number;
        posts: { calendar_entry_id: string; topic: string | null; channel: string | null; url: string | null; orders: number; sales: Envelope }[];
      }
    | undefined;
  const planned = (entries ?? []).filter((e) => e.status !== "cancelled");
  const sampleHref =
    realm === "demo" ? `${base}/daily` : `${base}/daily?sample=1`;

  const salesMax =
    sales?.status === "ok"
      ? Math.max(
          1,
          ...[...sales.by_channel, ...sales.unattributed].map((c) =>
            Number(c.sales.value ?? 0),
          ),
        )
      : 1;
  const share = (v: Envelope) =>
    `${Math.round((Number(v.value ?? 0) / salesMax) * 100)}%`;
  const figures = numbers
    ? [
        ...numbers.kpis.map((n) => ({
          key: n.key,
          n,
          label: kpiName(n.key.replace(/^kpi:/, ""), n.label),
          now: n.yesterday,
        })),
        ...numbers.orders.flatMap((n) => [
          {
            key: `${n.key}-n`,
            n,
            label: numbers.orders.length > 1 ? n.label : "Orders",
            now: n.yesterday,
            // The orders' change is their value's; the count shows the day before instead.
            before: n.day_before,
          },
          ...(n.value_yesterday
            ? [
                {
                  key: `${n.key}-v`,
                  n,
                  label:
                    numbers.orders.length > 1
                      ? `Sales after refunds (${n.value_yesterday.currency ?? ""})`
                      : "Sales after refunds",
                  now: n.value_yesterday,
                },
              ]
            : []),
        ]),
        ...numbers.spend.map((n) => ({
          key: n.key,
          n: { ...n, higher_is_better: false },
          label: numbers.spend.length > 1 ? n.label : "Ad spend",
          now: n.yesterday,
        })),
      ]
    : [];

  // The lead story: the day's biggest move among numbers with their own change.
  const moves = figures.filter(
    (f) => !("before" in f) && f.now.status === "ok" && f.n.change.status === "ok" && f.n.change.value !== null,
  );
  const lead = moves.reduce<(typeof moves)[number] | null>(
    (best, f) => (best === null || Math.abs(Number(f.n.change.value)) > Math.abs(Number(best.n.change.value)) ? f : best),
    null,
  );
  const leadChange = lead ? changeWords(lead.n.change, lead.n.higher_is_better ?? true) : null;
  const leadBefore = lead ? (lead.now === lead.n.value_yesterday ? lead.n.value_day_before : lead.n.day_before) : undefined;
  const badge = realm !== "demo";

  // Sections with nothing to show today fold into one short panel at the end.
  const quietRows: {
    id: string;
    kicker: string;
    head: string;
    body: string;
    art: ArtName;
    more: { href: string; label: string };
  }[] = [];
  if (sales && sales.status !== "ok")
    quietRows.push({
      id: "came-from",
      kicker: "Where sales came from",
      head: "Yesterday's customers",
      body: sales.reason ?? "Not known yet.",
      art: "shopping-bag",
      more: { href: `${base}/sales`, label: "Sales" },
    });
  if (postSales && postSales.posts.length === 0)
    quietRows.push({
      id: "post-sales",
      kicker: "What posts brought in",
      head: postSales.posts_with_links ? "No sale came through a post's link" : "Give your posts their own links",
      body: postSales.posts_with_links
        ? `${postSales.posts_with_links} post${postSales.posts_with_links === 1 ? " has" : "s have"} its own link; none led to an order yesterday.`
        : "Make a link for a post on Links & bio page, and the orders it brings in show here, post by post.",
      art: "coins",
      more: { href: `${base}/tracked-links`, label: "Links & bio page" },
    });
  if (page && posts.length === 0)
    quietRows.push({
      id: "posted",
      kicker: "Posted yesterday",
      head: "No post went out",
      body: "Nothing was published yesterday.",
      art: "megaphone",
      more: { href: `${base}/calendar`, label: "Calendar" },
    });
  if (trends && trends.length === 0)
    quietRows.push({
      id: "trending",
      kicker: "Trending",
      head: "Nothing new is rising",
      body: "From your own Search Console numbers; new ones show here as they appear.",
      art: "flame",
      more: { href: `${base}/trends`, label: "Trends" },
    });
  if (entries && planned.length === 0)
    quietRows.push({
      id: "calendar",
      kicker: "On today's calendar",
      head: "Nothing planned",
      body: "A free day: Plan my month can fill it.",
      art: "calendar",
      more: { href: `${base}/calendar`, label: "Calendar" },
    });
  const quiet = new Set(quietRows.map((q) => q.id));
  // The panels shown in full; with an odd number, the quiet panel takes the last half row.
  const fullPanels =
    1 +
    (quiet.has("came-from") ? 0 : 1) +
    (quiet.has("posted") ? 0 : 1) +
    (postSales && !quiet.has("post-sales") ? 1 : 0) +
    (trends !== undefined && !quiet.has("trending") ? 1 : 0) +
    (quiet.has("calendar") ? 0 : 1);

  return (
    <div className="flex flex-col gap-5">
      <header className="mos-paper">
        <div className="mos-masthead">
          <h1 className="mos-masthead-name">{DAILY_NAME}</h1>
          <p className="mos-masthead-line">
            <span>{today ? longDate(today) : "Today"}</span>
            <span>{DAILY_LINE}</span>
            {realm === "demo" ? (
              <span className="mos-live" data-tone="warning">
                Sample numbers
              </span>
            ) : null}
            <Link
              className="text-accent hover:text-accent-strong"
              href={sampleHref}
            >
              {realm === "demo" ? "Show real numbers" : "Show sample numbers"}
            </Link>
          </p>
        </div>
        {realm === "demo" ? (
          <p className="text-center text-[0.8125rem] text-fg-muted">
            These come from practice accounts and are never added to real ones.
          </p>
        ) : null}
        <section id="today" aria-labelledby="today-head" className="mos-front">
          <div className="mos-story mos-story-lead">
            <span className="mos-story-kicker">{lead ? `Yesterday's big story` : "Today"}</span>
            <h2 id="today-head" className="mos-story-head">
              {lead && leadChange
                ? `${lead.label} ${leadChange.text.charAt(0).toLowerCase()}${leadChange.text.slice(1)}`
                : page
                  ? leadHeadline(page.actions, waitingTotal)
                  : "Today's first thing could not be worked out"}
            </h2>
            {lead ? (
              <p className="mos-story-body">
                <Value v={lead.now} badge={false} /> on {page ? shortDate(page.day) : "yesterday"}
                {leadBefore ? (
                  <>
                    , against <Value v={leadBefore} badge={false} /> the day before.
                  </>
                ) : (
                  "."
                )}
              </p>
            ) : null}
            {page?.actions.length ? (
              <>
                {lead ? <span className="mos-story-kicker">First things today</span> : null}
                <ol className="mos-lines">
                  {page.actions.map((a, i) => (
                    <li key={a.key} className="mos-lines-row">
                      <span className="mos-week-name">{i + 1}</span>
                      <span className="min-w-0">
                        <span className="mos-lines-text">{a.title}</span>
                        <span className="mos-lines-meta">{a.why}</span>
                      </span>
                      <Link className="text-sm font-medium text-accent hover:text-accent-strong" href={`${base}/${a.page}`}>
                        Open ›
                      </Link>
                    </li>
                  ))}
                </ol>
              </>
            ) : (
              <p className="mos-story-body">
                {!page
                  ? "Try again in a minute."
                  : lead
                    ? "Your AI team has nothing waiting for you to start on."
                    : "Your AI team has nothing for you to start on. Here is how yesterday went."}
              </p>
            )}
          </div>
          {firstKpi && trendPaths.known > 1 ? (
            <figure className="flex flex-col gap-2" id="trend">
              <span className="mos-figure-label">
                {kpiName(firstKpi.key.replace(/^kpi:/, ""), firstKpi.label)}, last {TREND_DAYS} days
              </span>
              <span className="mos-front-number">
                <Value v={firstKpi.yesterday} badge={false} />
              </span>
              <div className="mos-spark-box">
                <svg
                  className="mos-spark"
                  viewBox="0 0 100 40"
                  preserveAspectRatio="none"
                  role="img"
                  aria-label={`${kpiName(firstKpi.key.replace(/^kpi:/, ""), firstKpi.label)} each day for the last ${TREND_DAYS} days: ${trendValues.map((v) => (v === null ? "no number" : count(v))).join(", ")}.`}
                >
                  <path className="mos-spark-fill" d={trendPaths.fill} />
                  <path className="mos-spark-line" d={trendPaths.line} />
                </svg>
                {trendPaths.last ? (
                  <span
                    className="mos-spark-pin"
                    aria-hidden="true"
                    style={{ "--x": `${trendPaths.last.x}%`, "--y": `${(trendPaths.last.y / 40) * 100}%` } as CSSProperties}
                  />
                ) : null}
              </div>
              <figcaption className="mos-bars-axis">
                <span>{trend?.points[0] ? shortDate(trend.points[0].period_start) : ""}</span>
                <span>Yesterday</span>
              </figcaption>
            </figure>
          ) : null}
        </section>
      </header>

      <section
        id="yesterday"
        aria-labelledby="yesterday-head"
        className="flex flex-col gap-3 scroll-mt-20"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2 px-1">
          <div>
            <span className="mos-story-kicker">
              {page ? `Yesterday, ${shortDate(page.day)}` : "Yesterday"}
            </span>
            <h2 id="yesterday-head" className="mos-panel-title text-lg">
              {!numbers
                ? "Could not be read"
                : anyNumber(page?.numbers as unknown as DailyNumber[])
                  ? "How the day went"
                  : "No numbers came in yet"}
            </h2>
          </div>
          <Link
            className="text-sm font-medium text-accent hover:text-accent-strong"
            href={`${base}/analytics`}
          >
            More on Results ›
          </Link>
        </div>
        {figures.length ? (
          <div className="mos-figures">
            {figures.map((f) => (
              <Figure
                key={f.key}
                n={f.n}
                label={f.label}
                now={f.now}
                before={"before" in f ? (f.before as Envelope) : undefined}
                badge={badge}
              />
            ))}
          </div>
        ) : null}
        {page ? (
          <p className="px-1 text-[0.8125rem] text-fg-muted">
            Set against the day before, in {zoneName(page.timezone)}. A number
            that has not come in shows as —, never 0.
          </p>
        ) : null}
      </section>

      <div className="mos-panels">
        <Panel
          id="waiting"
          kicker="Waiting on you"
          art="badge-check"
          head={
            waitingTotal === null
              ? "Could not be read"
              : waitingTotal === 0
                ? "Nothing waits for you"
                : `${waitingTotal} thing${waitingTotal === 1 ? "" : "s"} to decide`
          }
          more={
            waitingTotal
              ? { href: `${base}/approvals`, label: "All on Approvals" }
              : undefined
          }
        >
          <div id="decided" className="scroll-mt-20" aria-live="polite">
            {decided ? (
              <InlineAlert tone="success" title={decided} compact />
            ) : null}
            {closed ? (
              <InlineAlert tone="warning" title={closed} compact />
            ) : null}
          </div>
          {approvals?.length || drafts?.length ? (
            <ul className="flex flex-col">
              {(approvals ?? []).slice(0, WAITING_SHOWN).map((a) => {
                const what = actionName(a.action_request.action_type);
                const excerpt = requestExcerpt(a.action_request.payload);
                const here = approvableHere(
                  a,
                  ownRequest(a.action_request, me.id),
                );
                const channel = channelOf(a.action_request.payload);
                return (
                  <li key={a.id} className="mos-thumb-row">
                    <span
                      className="mos-thumb"
                      data-channel={channel ?? undefined}
                    >
                      <ChannelIcon channel={channel ?? ""} />
                    </span>
                    <span className="min-w-0">
                      <Link
                        className="mos-thumb-title hover:underline"
                        href={`${base}/approvals/${a.id}`}
                      >
                        {excerpt ? `${what}: ${excerpt}` : what}
                      </Link>
                      <span className="mos-thumb-meta">
                        {timeLeft(a.expires_at, now)}
                      </span>
                    </span>
                    {here ? (
                      <ActionForm
                        action={decideApproval.bind(
                          null,
                          org,
                          brand,
                          a.id,
                          "approve",
                        )}
                        submitLabel="Approve"
                        submitAriaLabel={`Approve ${what}`}
                        size="sm"
                      >
                        <input type="hidden" name="from" value="daily" />
                      </ActionForm>
                    ) : (
                      <Link
                        className="text-sm font-medium text-accent hover:text-accent-strong"
                        href={`${base}/approvals/${a.id}`}
                      >
                        Review ›
                      </Link>
                    )}
                  </li>
                );
              })}
              {(drafts ?? [])
                .slice(0, Math.max(0, WAITING_SHOWN - (approvals?.length ?? 0)))
                .map((d) => (
                  <li key={`${d.kind}-${d.id}`} className="mos-thumb-row">
                    <span className="mos-thumb">
                      <ChannelIcon channel="" />
                    </span>
                    <span className="min-w-0">
                      <Link
                        className="mos-thumb-title hover:underline"
                        href={d.href}
                      >
                        {d.title}
                      </Link>
                      <span className="mos-thumb-meta">{d.label}</span>
                    </span>
                    <Link
                      className="text-sm font-medium text-accent hover:text-accent-strong"
                      href={d.href}
                    >
                      Review ›
                    </Link>
                  </li>
                ))}
            </ul>
          ) : waitingTotal === 0 ? (
            <p className="mos-quiet">
              Your AI team will put posts and requests here when they need your
              yes.
            </p>
          ) : null}
        </Panel>

        {quiet.has("came-from") ? null : (
          <Panel
            id="came-from"
            kicker="Where sales came from"
            head="Yesterday's customers"
            art="shopping-bag"
            more={{ href: `${base}/sales`, label: "More on Sales" }}
          >
            {!sales ? (
              <p className="mos-quiet">Could not be read.</p>
            ) : sales.status !== "ok" ? (
              <p className="mos-quiet">{sales.reason ?? "Not known yet."}</p>
            ) : (
              <>
                <div className="mos-hbars">
                  {sales.by_channel.map((c) => (
                    <div
                      key={`${c.channel}-${c.sales.currency}`}
                      className="mos-hbar"
                      style={{ "--share": share(c.sales) } as CSSProperties}
                    >
                      <span className="mos-hbar-name">
                        {channelName(c.channel)} · {c.orders} order
                        {c.orders === 1 ? "" : "s"}
                      </span>
                      <span className="mos-hbar-num">
                        <Value v={c.sales} badge={badge} />
                      </span>
                    </div>
                  ))}
                  {sales.unattributed.map((u) => (
                    <div
                      key={`none-${u.sales.currency}`}
                      className="mos-hbar"
                      data-tone="quiet"
                      style={{ "--share": share(u.sales) } as CSSProperties}
                    >
                      <span className="mos-hbar-name">
                        No visit we can trace · {u.orders} order
                        {u.orders === 1 ? "" : "s"}
                      </span>
                      <span className="mos-hbar-num">
                        <Value v={u.sales} badge={badge} />
                      </span>
                    </div>
                  ))}
                </div>
                <p className="text-[0.8125rem] text-fg-muted">
                  By the last visit before each order. It says what came before
                  a sale, not that the sale needed it.
                </p>
              </>
            )}
          </Panel>
        )}

        {postSales && !quiet.has("post-sales") ? (
          <Panel
            id="post-sales"
            kicker="What posts brought in"
            head={`${postSales.posts.length} post${postSales.posts.length === 1 ? "" : "s"} brought in sales`}
            art="coins"
            more={{ href: `${base}/tracked-links`, label: "Links & bio page" }}
          >
            <ul className="mos-lines">
              {postSales.posts.map((p) => (
                <li key={`${p.calendar_entry_id}-${p.sales.currency}`} className="mos-thumb-row">
                  <span className="mos-thumb" data-channel={p.channel ?? undefined}>
                    <ChannelIcon channel={p.channel ?? ""} />
                  </span>
                  <span className="min-w-0">
                    {p.url ? (
                      <a className="mos-thumb-title hover:underline" href={p.url} target="_blank" rel="noreferrer">
                        {p.topic ?? "A post"}
                      </a>
                    ) : (
                      <Link className="mos-thumb-title hover:underline" href={`${base}/calendar/${p.calendar_entry_id}`}>
                        {p.topic ?? "A post"}
                      </Link>
                    )}
                    <span className="mos-thumb-meta">
                      {p.channel ? `${channelName(p.channel)} · ` : ""}
                      {p.orders} order{p.orders === 1 ? "" : "s"}
                    </span>
                  </span>
                  <span className="mos-lines-num">
                    <Value v={p.sales} badge={badge} />
                  </span>
                </li>
              ))}
            </ul>
            <p className="text-[0.8125rem] text-fg-muted">Orders whose last visit came through the post&apos;s own link.</p>
          </Panel>
        ) : null}

        {quiet.has("posted") ? null : (
          <Panel
            id="posted"
            kicker="Posted yesterday"
            art="megaphone"
            head={
              posts.length
                ? `${posts.length} post${posts.length === 1 ? "" : "s"} went out`
                : "No post went out"
            }
            more={{ href: `${base}/calendar`, label: "Calendar" }}
          >
            {posts.length ? (
              <ul className="flex flex-col">
                {posts.map((p) => (
                  <li key={p.publication_id} className="mos-thumb-row">
                    <span className="mos-thumb" data-channel={p.channel}>
                      <ChannelIcon channel={p.channel} />
                    </span>
                    <span className="min-w-0">
                      {p.url ? (
                        <a
                          className="mos-thumb-title hover:underline"
                          href={p.url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {p.topic ?? `${channelName(p.channel)} post`}
                        </a>
                      ) : (
                        <span className="mos-thumb-title">
                          {p.topic ?? `${channelName(p.channel)} post`}
                        </span>
                      )}
                      <span className="mos-thumb-meta">
                        {channelName(p.channel)} · seen
                      </span>
                    </span>
                    <span className="mos-lines-num">
                      <Value v={p.impressions} badge={badge} />
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mos-quiet">
                {page
                  ? "Nothing was published yesterday."
                  : "Could not be read."}
              </p>
            )}
          </Panel>
        )}

        {trends !== undefined && !quiet.has("trending") ? (
          <Panel
            id="trending"
            kicker="Trending"
            art="flame"
            head={trends?.length ? "Rising searches" : "Nothing new is rising"}
            more={{ href: `${base}/trends`, label: "All trends" }}
          >
            {trends === null ? (
              <p className="mos-quiet">Could not be read.</p>
            ) : trends.length ? (
              <ul className="mos-lines">
                {trends.map((t) => (
                  <li key={t.id} className="mos-lines-row">
                    <span aria-hidden="true">↗</span>
                    <span className="mos-lines-text">
                      &ldquo;{t.term}&rdquo;
                    </span>
                    <Badge tone="accent">{trendKind(t.kind, "", false)}</Badge>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mos-quiet">
                From your own Search Console numbers; new ones show here as they
                appear.
              </p>
            )}
          </Panel>
        ) : null}

        {quiet.has("calendar") ? null : (
          <Panel
            id="calendar"
            kicker="On today's calendar"
            art="calendar"
            head={
              planned.length ? `${planned.length} planned` : "Nothing planned"
            }
            more={{ href: `${base}/calendar`, label: "Calendar" }}
          >
            {entries === null ? (
              <p className="mos-quiet">Could not be read.</p>
            ) : planned.length ? (
              <ul className="flex flex-col">
                {planned.map((e) => (
                  <li key={e.id} className="mos-thumb-row">
                    <span className="mos-thumb" data-channel={e.channel}>
                      <ChannelIcon channel={e.channel} />
                    </span>
                    <span className="min-w-0">
                      <Link
                        className="mos-thumb-title hover:underline"
                        href={`${base}/calendar/${e.id}`}
                      >
                        {e.topic}
                      </Link>
                      <span className="mos-thumb-meta">
                        {channelName(e.channel)} ·{" "}
                        {dateTime(e.planned_at, zone)}
                      </span>
                    </span>
                    <span />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mos-quiet">
                A free day: Plan my month can fill it.
              </p>
            )}
          </Panel>
        )}
        {offerEmail ? (
        <Panel
          id="by-email"
          kicker="By email"
          art="mail"
          wide
          head={morning ? `${DAILY_NAME} comes by email at ${morning.time_of_day.slice(0, 5)}` : `Get ${DAILY_NAME} by email each morning`}
        >
          {query.email === "on" ? <InlineAlert tone="success" title="Done. Tomorrow morning's page comes to your inbox." /> : null}
          <p className="text-[0.8125rem] text-fg-muted">
            {morning
              ? `It goes to ${me.email}${morning.status === "paused" ? ", and it is paused now" : ""}. It holds real numbers only, never sample ones.`
              : `This page in your inbox, sent to ${me.email} with yesterday's real numbers. A number not known yet is said so, never shown as zero.`}
          </p>
          {morning ? (
            <Link className="text-sm font-medium text-accent hover:text-accent-strong" href={`${base}/schedules`}>
              Change the time or turn it off ›
            </Link>
          ) : (
            <ActionForm action={emailMeTheDailyGrow.bind(null, org, brand)} submitLabel="Email it to me" className="flex flex-wrap items-end gap-3">
              <Field id="morning-time" label="At what time">
                <Input id="morning-time" type="time" name="time_of_day" defaultValue={MORNING_TIME} required className="w-32" />
              </Field>
            </ActionForm>
          )}
        </Panel>
      ) : null}
        {quietRows.length ? (
          <section
            className="mos-panel"
            data-wide={fullPanels % 2 === 0 ? "" : undefined}
            aria-label="Quiet today"
          >
            <div className="mos-quiet-rows">
              {quietRows.map((q) => (
                <QuietRow key={q.id} {...q} />
              ))}
            </div>
          </section>
        ) : null}
      </div>


    </div>
  );
}

/** The day `n` days before a plain date ("2026-12-27"). */
function daysBefore(day: string, n: number): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - n);
  return d.toISOString().slice(0, 10);
}

/** The channel a request is for, when its payload names one (a post's), for its mark. */
function channelOf(payload: Record<string, unknown>): string | null {
  const c = payload.channel ?? payload.platform;
  return typeof c === "string" ? c : null;
}
