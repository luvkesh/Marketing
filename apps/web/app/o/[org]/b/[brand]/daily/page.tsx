import { Badge, Field, InlineAlert, Input } from "@mos/ui";
import Link from "next/link";
import type { ReactNode } from "react";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { closedMessage, decidedMessage, ownRequest, requestExcerpt, timeLeft } from "@/lib/approvals";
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
import { can, rightsIn } from "@/lib/roles";
import { MORNING_TIME, myMorning } from "@/lib/scheduled-tasks";
import { soft } from "@/lib/soft-read";
import { trendKind } from "@/lib/trend-pages";
import { readWaiting } from "@/lib/waiting";
import { dateTime, zoneName } from "@/lib/when";

import { decideApproval } from "../approvals/actions";
import { emailMeTheDailyGrow } from "./actions";

const TRENDS_SHOWN = 3;
const TONE = { up: "success", down: "danger", flat: "neutral", none: "neutral" } as const;

function Story({
  kicker,
  head,
  children,
  more,
  id,
}: {
  kicker: string;
  head: string;
  children: ReactNode;
  more?: { href: string; label: string };
  id?: string;
}) {
  return (
    <article id={id} className="mos-story scroll-mt-20" aria-labelledby={id ? `${id}-head` : undefined}>
      <span className="mos-story-kicker">{kicker}</span>
      <h2 id={id ? `${id}-head` : undefined} className="mos-story-head">
        {head}
      </h2>
      {children}
      {more ? (
        <Link className="text-sm font-medium text-accent hover:text-accent-strong" href={more.href}>
          {more.label} ›
        </Link>
      ) : null}
    </article>
  );
}

function Value({ v }: { v: Envelope }) {
  return (
    <MetricValue
      value={v.value}
      status={v.status}
      unit={v.unit}
      currency={v.currency}
      classification={v.classification}
      reason={v.reason}
      provisional={v.provisional}
      realm={v.data_realm}
    />
  );
}

function NumberRow({ n, label, now }: { n: DailyNumber; label: string; now: Envelope }) {
  const change = changeWords(n.change, n.higher_is_better ?? true);
  return (
    <div className="mos-story-row">
      <span className="min-w-0">{label}</span>
      <span className="flex flex-wrap items-baseline gap-2">
        <Value v={now} />
        {/* With no number for yesterday the "—" carries the reason; a change would only repeat it. */}
        {now.status === "ok" ? <Badge tone={TONE[change.tone]}>{change.text}</Badge> : null}
      </span>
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
    soft(client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/daily-page", { params: { path, query: { realm } } }).then(data)),
  ]);
  const rights = rightsIn(me, org);
  const today = page?.today ?? null;
  const [waiting, trends, entries, kinds, tasks] = await Promise.all([
    readWaiting(client, org, brand, me, rights).catch(() => null),
    can(rights, "knowledge.read")
      ? soft(
          client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/trends", { params: { path, query: { status: "new", limit: TRENDS_SHOWN } } })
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
  const postSales = page?.post_sales as
    | {
        posts_with_links: number;
        posts: { calendar_entry_id: string; topic: string | null; channel: string | null; url: string | null; orders: number; sales: Envelope }[];
      }
    | undefined;
  const posts = (page?.posts ?? []) as { publication_id: string; channel: string; url: string | null; impressions: Envelope }[];
  const planned = (entries ?? []).filter((e) => e.status !== "cancelled");
  const sampleHref = realm === "demo" ? `${base}/daily` : `${base}/daily?sample=1`;

  return (
    <div className="mos-paper">
      <header className="mos-masthead">
        <h1 className="mos-masthead-name">{DAILY_NAME}</h1>
        <p className="mos-masthead-line">
          <span>{today ? longDate(today) : "Today"}</span>
          <span>{DAILY_LINE}</span>
          <Link className="text-accent hover:text-accent-strong" href={sampleHref}>
            {realm === "demo" ? "Show real numbers" : "Show sample numbers"}
          </Link>
        </p>
      </header>
      {realm === "demo" ? (
        <InlineAlert tone="warning" title="Sample numbers">
          These come from practice accounts and are never added to real ones.
        </InlineAlert>
      ) : null}

      <Story
        id="today"
        kicker="Today"
        head={page ? leadHeadline(page.actions, waitingTotal) : "Today's first thing could not be worked out"}
      >
        <div className="mos-story-lead flex flex-col gap-2">
          {page?.actions.length ? (
            <ol className="mos-story-list">
              {page.actions.map((a) => (
                <li key={a.key} className="mos-story-row">
                  <span className="min-w-0">
                    <span className="font-medium">{a.title}</span>
                    <span className="block text-[0.8125rem] text-fg-muted">{a.why}</span>
                  </span>
                  <Link className="text-sm font-medium text-accent hover:text-accent-strong" href={`${base}/${a.page}`}>
                    Open ›
                  </Link>
                </li>
              ))}
            </ol>
          ) : (
            <p className="mos-story-body">
              {page ? "Your AI team has nothing for you to start on. The sections below say how yesterday went." : "Try again in a minute."}
            </p>
          )}
        </div>
      </Story>

      <div className="mos-paper-columns">
        <Story
          id="waiting"
          kicker="Waiting on you"
          head={
            waitingTotal === null
              ? "Could not be read"
              : waitingTotal === 0
                ? "Nothing waits for you"
                : `${waitingTotal} thing${waitingTotal === 1 ? "" : "s"} to decide`
          }
          more={waitingTotal ? { href: `${base}/approvals`, label: "All on Approvals" } : undefined}
        >
          <div id="decided" className="scroll-mt-20" aria-live="polite">
            {decided ? <InlineAlert tone="success" title={decided} compact /> : null}
            {closed ? <InlineAlert tone="warning" title={closed} compact /> : null}
          </div>
          {approvals?.length || drafts?.length ? (
            <ul className="mos-story-list">
              {(approvals ?? []).slice(0, WAITING_SHOWN).map((a) => {
                const what = actionName(a.action_request.action_type);
                const excerpt = requestExcerpt(a.action_request.payload);
                const here = approvableHere(a, ownRequest(a.action_request, me.id));
                return (
                  <li key={a.id} className="mos-story-row">
                    <span className="min-w-0">
                      <Link className="font-medium hover:underline" href={`${base}/approvals/${a.id}`}>
                        {excerpt ? `${what}: ${excerpt}` : what}
                      </Link>
                      <span className="block text-[0.8125rem] text-fg-muted">{timeLeft(a.expires_at, now)}</span>
                    </span>
                    {here ? (
                      <ActionForm
                        action={decideApproval.bind(null, org, brand, a.id, "approve")}
                        submitLabel="Approve"
                        submitAriaLabel={`Approve ${what}`}
                        size="sm"
                      >
                        <input type="hidden" name="from" value="daily" />
                      </ActionForm>
                    ) : (
                      <Link className="text-sm font-medium text-accent hover:text-accent-strong" href={`${base}/approvals/${a.id}`}>
                        Review ›
                      </Link>
                    )}
                  </li>
                );
              })}
              {(drafts ?? []).slice(0, Math.max(0, WAITING_SHOWN - (approvals?.length ?? 0))).map((d) => (
                <li key={`${d.kind}-${d.id}`} className="mos-story-row">
                  <span className="min-w-0">
                    <span className="block text-[0.8125rem] text-fg-muted">{d.label}</span>
                    <Link className="font-medium hover:underline" href={d.href}>
                      {d.title}
                    </Link>
                  </span>
                  <Link className="text-sm font-medium text-accent hover:text-accent-strong" href={d.href}>
                    Review ›
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
        </Story>

        <Story
          id="yesterday"
          kicker={page ? `Yesterday, ${shortDate(page.day)}` : "Yesterday"}
          head={!numbers ? "Could not be read" : anyNumber(page?.numbers as unknown as DailyNumber[]) ? "How the day went" : "No numbers came in yet"}
          more={{ href: `${base}/analytics`, label: "More on Results" }}
        >
          {numbers ? (
            <div className="mos-story-list">
              {numbers.kpis.map((n) => (
                <NumberRow key={n.key} n={n} label={kpiName(n.key.replace(/^kpi:/, ""), n.label)} now={n.yesterday} />
              ))}
            </div>
          ) : null}
          {page ? (
            <p className="text-[0.8125rem] text-fg-muted">
              Set against the day before, in {zoneName(page.timezone)}. A number that has not come in shows as —, never 0.
            </p>
          ) : null}
        </Story>

        <Story id="money" kicker="Money" head="Sales and ad spend" more={{ href: `${base}/money`, label: "More on Money" }}>
          {numbers ? (
            <div className="mos-story-list">
              {numbers.orders.map((n) => (
                <NumberRow key={`${n.key}-n`} n={n} label={numbers.orders.length > 1 ? n.label : "Orders"} now={n.yesterday} />
              ))}
              {numbers.orders.map((n) =>
                n.value_yesterday ? <NumberRow key={`${n.key}-v`} n={n} label={numbers.orders.length > 1 ? `Sales after refunds (${n.value_yesterday.currency ?? ""})` : "Sales after refunds"} now={n.value_yesterday} /> : null,
              )}
              {numbers.spend.map((n) => (
                <NumberRow key={n.key} n={{ ...n, higher_is_better: false }} label={numbers.spend.length > 1 ? n.label : "Ad spend"} now={n.yesterday} />
              ))}
            </div>
          ) : (
            <p className="mos-story-body">Could not be read.</p>
          )}
        </Story>

        <Story id="came-from" kicker="Where sales came from" head="Yesterday's customers" more={{ href: `${base}/sales`, label: "More on Sales" }}>
          {!sales ? (
            <p className="mos-story-body">Could not be read.</p>
          ) : sales.status !== "ok" ? (
            <p className="mos-story-body">{sales.reason ?? "Not known yet."}</p>
          ) : (
            <div className="mos-story-list">
              {sales.by_channel.map((c) => (
                <div key={`${c.channel}-${c.sales.currency}`} className="mos-story-row">
                  <span>
                    {channelName(c.channel)}
                    <span className="block text-[0.8125rem] text-fg-muted">
                      {c.orders} order{c.orders === 1 ? "" : "s"}
                    </span>
                  </span>
                  <Value v={c.sales} />
                </div>
              ))}
              {sales.unattributed.map((u) => (
                <div key={`none-${u.sales.currency}`} className="mos-story-row">
                  <span>
                    No visit we can trace
                    <span className="block text-[0.8125rem] text-fg-muted">
                      {u.orders} order{u.orders === 1 ? "" : "s"}
                    </span>
                  </span>
                  <Value v={u.sales} />
                </div>
              ))}
              <p className="pt-2 text-[0.8125rem] text-fg-muted">By the last visit before each order. It says what came before a sale, not that the sale needed it.</p>
            </div>
          )}
        </Story>

        <Story
          id="post-sales"
          kicker="What posts brought in"
          head={
            !postSales
              ? "Could not be read"
              : postSales.posts.length
                ? `${postSales.posts.length} post${postSales.posts.length === 1 ? "" : "s"} brought in sales`
                : postSales.posts_with_links
                  ? "No sale came through a post's link"
                  : "Give your posts their own links"
          }
          more={{ href: `${base}/tracked-links`, label: "Links & bio page" }}
        >
          {postSales?.posts.length ? (
            <div className="mos-story-list">
              {postSales.posts.map((p) => (
                <div key={`${p.calendar_entry_id}-${p.sales.currency}`} className="mos-story-row">
                  <span className="min-w-0">
                    {p.url ? (
                      <a className="font-medium hover:underline" href={p.url} target="_blank" rel="noreferrer">
                        {p.topic ?? "A post"}
                      </a>
                    ) : (
                      <Link className="font-medium hover:underline" href={`${base}/calendar/${p.calendar_entry_id}`}>
                        {p.topic ?? "A post"}
                      </Link>
                    )}
                    <span className="block text-[0.8125rem] text-fg-muted">
                      {p.channel ? `${channelName(p.channel)} · ` : ""}
                      {p.orders} order{p.orders === 1 ? "" : "s"}
                    </span>
                  </span>
                  <Value v={p.sales} />
                </div>
              ))}
              <p className="pt-2 text-[0.8125rem] text-fg-muted">Orders whose last visit came through the post&apos;s own link.</p>
            </div>
          ) : postSales ? (
            <p className="mos-story-body">
              {postSales.posts_with_links
                ? `${postSales.posts_with_links} post${postSales.posts_with_links === 1 ? " has" : "s have"} its own link; none led to an order yesterday.`
                : "Make a link for a post on Links & bio page, and the orders it brings in show here, post by post."}
            </p>
          ) : null}
        </Story>

        <Story id="posted" kicker="Posted yesterday" head={posts.length ? `${posts.length} post${posts.length === 1 ? "" : "s"} went out` : "No post went out"} more={{ href: `${base}/calendar`, label: "Calendar" }}>
          {posts.length ? (
            <div className="mos-story-list">
              {posts.map((p) => (
                <div key={p.publication_id} className="mos-story-row">
                  <span>
                    {p.url ? (
                      <a className="hover:underline" href={p.url} target="_blank" rel="noreferrer">
                        {channelName(p.channel)} post
                      </a>
                    ) : (
                      `${channelName(p.channel)} post`
                    )}
                    <span className="block text-[0.8125rem] text-fg-muted">Seen</span>
                  </span>
                  <Value v={p.impressions} />
                </div>
              ))}
            </div>
          ) : (
            <p className="mos-story-body">{page ? "Nothing was published yesterday." : "Could not be read."}</p>
          )}
        </Story>

        {trends !== undefined ? (
          <Story id="trending" kicker="Trending" head={trends?.length ? "Rising searches" : "Nothing new is rising"} more={{ href: `${base}/trends`, label: "All trends" }}>
            {trends === null ? (
              <p className="mos-story-body">Could not be read.</p>
            ) : trends.length ? (
              <div className="mos-story-list">
                {trends.map((t) => (
                  <div key={t.id} className="mos-story-row">
                    <span className="min-w-0 font-medium">{t.term}</span>
                    <Badge tone="accent">{trendKind(t.kind, "", false)}</Badge>
                  </div>
                ))}
              </div>
            ) : (
              <p className="mos-story-body">From your own Search Console numbers; new ones show here as they appear.</p>
            )}
          </Story>
        ) : null}

        <Story id="calendar" kicker="On today's calendar" head={planned.length ? `${planned.length} planned` : "Nothing planned"} more={{ href: `${base}/calendar`, label: "Calendar" }}>
          {entries === null ? (
            <p className="mos-story-body">Could not be read.</p>
          ) : planned.length ? (
            <div className="mos-story-list">
              {planned.map((e) => (
                <div key={e.id} className="mos-story-row">
                  <Link className="min-w-0 font-medium hover:underline" href={`${base}/calendar/${e.id}`}>
                    {e.topic}
                  </Link>
                  <span className="text-[0.8125rem] text-fg-muted">
                    {channelName(e.channel)} · {dateTime(e.planned_at, zone)}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="mos-story-body">A free day: Plan my month can fill it.</p>
          )}
        </Story>
      </div>

      {offerEmail ? (
        <Story
          id="by-email"
          kicker="By email"
          head={morning ? `${DAILY_NAME} comes by email at ${morning.time_of_day.slice(0, 5)}` : `Get ${DAILY_NAME} by email each morning`}
        >
          {query.email === "on" ? <InlineAlert tone="success" title="Done. Tomorrow morning's page comes to your inbox." /> : null}
          <p className="mos-story-body">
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
        </Story>
      ) : null}
    </div>
  );
}
