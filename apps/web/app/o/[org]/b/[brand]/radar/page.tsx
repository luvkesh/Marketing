import {
  Badge,
  Disclosure,
  Field,
  Input,
  PageHeader,
  Select,
} from "@mos/ui";
import Link from "next/link";
import type { CSSProperties } from "react";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelIcon } from "@/components/channel-icon";
import { MetricValue } from "@/components/metric-value";
import { WeekStrip } from "@/components/week-strip";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { count, countOf } from "@/lib/numbers";
import {
  MAX_HOOK,
  RADAR_LINE,
  RADAR_NAME,
  WEEK,
  barsOf,
  countText,
  hookFrom,
  hueOf,
  liftAt,
  liftShort,
  platformName,
  shortCount,
  sourceText,
} from "@/lib/radar";
import { can, rightsIn } from "@/lib/roles";
import { dateOnly, dateTime } from "@/lib/when";

import {
  decideSpark,
  deleteHook,
  pauseAccount,
  planWeek,
  readAccount,
  saveHook,
  watchAccount,
  watchFromLists,
} from "./actions";

type SparkOut = components["schemas"]["RadarSparkOut"];
type MetricLike = Pick<
  SparkOut["lift"],
  | "value"
  | "status"
  | "unit"
  | "currency"
  | "classification"
  | "reason"
  | "inputs"
>;
type Spark = Omit<SparkOut, "lift"> & { lift: MetricLike };
type Hook = components["schemas"]["RadarHookOut"];
type Account = components["schemas"]["RadarAccountOut"];

/** Spark Radar: videos in the brand's field that took off far above their account's usual
 * views, what was different about them (worked out in code), opening lines saved from them,
 * and the next seven videos planned on those lines by the video maker's AI director. */
export default async function Radar({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ show?: string; video?: string }>;
}) {
  const { org, brand } = await params;
  const { show, video } = await searchParams;
  const keptOnly = show === "kept";
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/radar`);
  const path = { org_id: org, brand_id: brand };
  const [me, sparks, hooks, accounts, zone] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-sparks", {
        params: { path, query: keptOnly ? { status: "kept" } : {} },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-hooks", {
        params: { path },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-accounts", {
        params: { path },
      })
      .then(data),
    brandTimeZone(org, brand),
  ]);
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "knowledge.write");
  const canMake = can(rights, "creative.write");
  // The video in the spotlight (the top one unless a tile was picked), with all of its
  // account's videos for the bars against that account's usual views.
  const chosen = sparks.find((s) => s.id === video) ?? sparks[0] ?? null;
  const chosenVideos = chosen
    ? await client
        .GET(
          "/api/v1/orgs/{org_id}/brands/{brand_id}/radar-accounts/{account_id}/videos",
          {
            params: { path: { ...path, account_id: chosen.account_id } },
          },
        )
        .then((r) => r.data ?? null)
        .catch(() => null)
    : null;
  const tileHref = (id: string) =>
    `${base}/radar?${keptOnly ? "show=kept&" : ""}video=${id}#spotlight`;
  const active = accounts.filter((a) => a.status === "active").length;
  const accountsPanel = (
    <section aria-labelledby="rd-accounts" className="mos-panel" data-wide>
      <div className="mos-panel-head">
        <h2 id="rd-accounts" className="mos-panel-title">
          <Art name="binoculars" size={28} />
          Accounts you watch
        </h2>
        {accounts.length ? (
          <span className="mos-panel-count">
            <b>{accounts.length}</b>
            {accounts.length === 1 ? "account" : "accounts"}
          </span>
        ) : null}
      </div>
      {canWrite ? (
        <div className="flex flex-col gap-3">
          <ActionForm
            action={watchAccount.bind(null, org, brand)}
            submitLabel="Watch"
            resetOnSuccess
            className="mos-inline-form"
          >
            <Field
              id="rd-handle"
              label="Handle"
              hint="A public business or creator account, for example @goa_trips."
            >
              <Input id="rd-handle" name="handle" maxLength={31} required />
            </Field>
            <Disclosure
              keepMounted
              label="More options"
              openLabel="Fewer options"
            >
              <div className="flex flex-col gap-3 pt-2">
                <Field id="rd-platform" label="Platform">
                  <Select
                    id="rd-platform"
                    name="platform"
                    defaultValue="instagram"
                  >
                    <option value="instagram">Instagram</option>
                    <option value="youtube">YouTube</option>
                  </Select>
                </Field>
                <label
                  htmlFor="rd-demo"
                  className="flex items-center gap-2 text-[0.8125rem]"
                >
                  <input id="rd-demo" type="checkbox" name="demo" value="1" />
                  Use test data (simulated videos, badged Demo)
                </label>
              </div>
            </Disclosure>
          </ActionForm>
          <ActionForm
            action={watchFromLists.bind(null, org, brand)}
            submitLabel="Watch my creators and competitors"
            variant="secondary"
            wrapLabel
          />
        </div>
      ) : null}
      {accounts.length === 0 ? (
        <p className="mos-quiet">
          No accounts yet. Watch one above, or bring in your creators and
          competitors.
        </p>
      ) : (
        <ul className="flex flex-col" data-testid="radar-accounts">
          {accounts.map((a) => (
            <AccountItem
              key={a.id}
              a={a}
              org={org}
              brand={brand}
              zone={zone}
              canWrite={canWrite}
            />
          ))}
        </ul>
      )}
    </section>
  );
  return (
    <>
      <PageHeader
        title={RADAR_NAME}
        description={RADAR_LINE}
        actions={
          <span className="mos-live" data-tone={active ? undefined : "quiet"}>
            {active
              ? `Watching ${countOf(active, "account")}`
              : "Not watching yet"}
          </span>
        }
      />

      <div className="mos-panels">
        <section aria-labelledby="rd-sparks" className="mos-panel" data-wide>
          <div className="mos-panel-head">
            <h2 id="rd-sparks" className="mos-panel-title">
              <Art name="rocket" size={28} />
              Taking off
            </h2>
            <div className="flex flex-wrap items-center gap-3">
              {sparks.length ? (
                <span className="mos-panel-count">
                  <b>{sparks.length}</b>
                  {sparks.length === 1 ? "video" : "videos"} far above usual
                </span>
              ) : null}
              <nav aria-label="Which videos" className="mos-segmented">
                {keptOnly ? (
                  <Link href={`${base}/radar`}>All</Link>
                ) : (
                  <span aria-current="page">All</span>
                )}
                {keptOnly ? (
                  <span aria-current="page">Saved from</span>
                ) : (
                  <Link href={`${base}/radar?show=kept`}>Saved from</Link>
                )}
              </nav>
            </div>
          </div>
          {sparks.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-6 text-center">
              <Art name="rocket" size={88} />
              <p className="font-semibold">{keptOnly ? "No saved lines from videos yet" : "Nothing taking off yet"}</p>
              <p className="max-w-md text-[0.8125rem] text-fg-muted">
                {accounts.length === 0
                  ? "Watch a few accounts in your field to see which of their videos break out."
                  : "None of the accounts you watch has a video far above its usual views right now."}
              </p>
              {accounts.length === 0 && canWrite ? (
                <a className="text-sm font-medium text-accent hover:text-accent-strong" href="#rd-accounts">
                  Watch your first account ›
                </a>
              ) : null}
            </div>
          ) : (
            <ul className="mos-vtiles" aria-label="Videos taking off">
              {sparks.map((s) => (
                <li key={s.id} data-testid="spark-tile">
                  <VideoTile
                    s={s}
                    href={tileHref(s.id)}
                    chosen={s.id === chosen?.id}
                  />
                </li>
              ))}
            </ul>
          )}
        </section>

        {chosen ? (
          <SparkItem
            key={chosen.id}
            s={chosen}
            videos={chosenVideos}
            org={org}
            brand={brand}
            zone={zone}
            canWrite={canWrite}
          />
        ) : null}

        <section aria-labelledby="rd-hooks" className="mos-panel" data-wide>
          <div className="mos-panel-head">
            <h2 id="rd-hooks" className="mos-panel-title">
              <Art name="message-quote" size={28} />
              Your opening lines
            </h2>
            {hooks.length ? (
              <span className="mos-panel-count">
                <b>{hooks.length}</b>
                {hooks.length === 1 ? "line" : "lines"} saved
              </span>
            ) : null}
          </div>
          {hooks.length === 0 ? (
            <p className="mos-quiet">
              Save an opening line from a video that is taking off, or write
              your own, to build your next videos on.
            </p>
          ) : (
            <HookPlanner
              hooks={hooks}
              org={org}
              brand={brand}
              canMake={canMake}
              canWrite={canWrite}
            />
          )}
          {canWrite ? (
            <Disclosure label="Write an opening line yourself" openLabel="Hide">
              <ActionForm
                action={saveHook.bind(null, org, brand, null)}
                submitLabel="Save the line"
                resetOnSuccess
                className="flex flex-col gap-3 pt-2"
              >
                <Field
                  id="rd-own"
                  label="Opening line"
                  hint={`What is said or shown in the first seconds, at most ${MAX_HOOK} characters.`}
                >
                  <Input
                    id="rd-own"
                    name="text"
                    maxLength={MAX_HOOK}
                    required
                  />
                </Field>
              </ActionForm>
            </Disclosure>
          ) : null}
        </section>

        {accountsPanel}
        <div data-wide>
          <Disclosure
            label={`How ${RADAR_NAME} works`}
            openLabel="Hide how it works"
          >
            <div className="flex max-w-2xl flex-col gap-2 text-[0.8125rem] text-fg-muted">
              <p>
                Watch public accounts in your field: creators, competitors, or
                any business account you admire. Each video&apos;s views are
                compared with the middle of that same account&apos;s other
                videos, so a small account&apos;s hit counts as much as a big
                one&apos;s. A video at 3 times its usual views or more is taking
                off.
              </p>
              <p>
                For each one you see what was different about it next to that
                account&apos;s other videos: its opening line, its length, how
                much people commented. That is what stood out, not proof of why
                it worked. Videos less than a day old, or without view counts,
                are left out rather than guessed.
              </p>
              <p>
                Save the opening lines worth borrowing, then have your AI
                director plan your next {WEEK} videos on them, in your own words
                and brand. Counts come from the platform itself; nothing is
                copied from anyone&apos;s video.
              </p>
            </div>
          </Disclosure>
        </div>
      </div>
    </>
  );
}

/** One video as an upright tile: its picture, or its opening line on a gradient. */
function VideoTile({
  s,
  href,
  chosen = false,
}: {
  s: Spark;
  href?: string;
  chosen?: boolean;
}) {
  const lift = liftShort(s.lift.value);
  const face = (
    <span className="mos-vtile-face">
      {s.thumbnail_url ? (
        // A platform picture that changes address on every read: no optimizer.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={s.thumbnail_url}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
        />
      ) : null}
      <span className="mos-vtile-chips">
        {lift ? (
          <span className="mos-vchip" data-tone="grow">
            {lift} usual
          </span>
        ) : null}
        {s.data_realm === "demo" ? (
          <span className="mos-vchip" data-tone="demo">
            Demo
          </span>
        ) : null}
      </span>
      <span className="flex min-w-0 flex-col gap-1.5">
        {s.thumbnail_url ? null : (
          <span className="mos-vtile-line">{s.opening_line}</span>
        )}
        {s.views !== null ? (
          <span className="mos-vchip self-start">▶ {shortCount(s.views)}</span>
        ) : null}
      </span>
    </span>
  );
  const cap = (
    <span className="mos-vtile-cap">
      <ChannelIcon channel={s.platform} className="size-3.5 shrink-0" />
      <span>@{s.handle}</span>
    </span>
  );
  const label = `“${s.opening_line}” by @${s.handle}${s.views !== null ? `, ${countText(s.views, "view")}` : ""}`;
  return href ? (
    <a
      className="mos-vtile"
      href={href}
      aria-label={label}
      aria-current={chosen ? "true" : undefined}
      data-hue={hueOf(s.id)}
      data-chosen={chosen ? "" : undefined}
    >
      {face}
      {cap}
    </a>
  ) : (
    <div className="mos-vtile" data-hue={hueOf(s.id)}>
      {face}
      {cap}
    </div>
  );
}

function SparkItem({
  s,
  videos,
  org,
  brand,
  zone,
  canWrite,
}: {
  s: Spark;
  videos: Spark[] | null;
  org: string;
  brand: string;
  zone: string;
  canWrite: boolean;
}) {
  const usual = s.lift.inputs?.usual_views
    ? Number(s.lift.inputs.usual_views)
    : null;
  const chart = videos ? barsOf(videos, usual) : null;
  const facts = [
    s.duration_seconds !== null ? `${s.duration_seconds} s` : null,
    countText(s.likes, "like"),
    countText(s.comments, "comment"),
  ].filter((c): c is string => c !== null);
  return (
    <section
      id="spotlight"
      className="mos-panel scroll-mt-20"
      data-wide
      data-testid="spark"
      aria-label={`In the spotlight: “${s.opening_line}”`}
    >
      <div className="mos-spot">
        <VideoTile s={s} />
        <div className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
            <span className="min-w-0 text-fg-muted wrap-anywhere">
              @{s.handle} on {platformName(s.platform)},{" "}
              {dateOnly(s.posted_at, zone)}
            </span>
            {s.status === "kept" ? (
              <Badge tone="success">Line saved</Badge>
            ) : null}
            {s.data_realm === "demo" ? (
              <Badge tone="warning">Demo data</Badge>
            ) : null}
            {s.permalink ? (
              <a
                className="text-accent hover:underline"
                href={s.permalink}
                target="_blank"
                rel="noreferrer noopener"
              >
                Open on {platformName(s.platform)}
              </a>
            ) : null}
          </div>
          <p className="text-lg font-semibold tracking-tight wrap-anywhere">
            &ldquo;{s.opening_line}&rdquo;
          </p>
          <div className="mos-spot-story">
            <div className="mos-why">
              <p className="mos-why-title">
                <span aria-hidden="true">✦</span> What was different
              </p>
              <p className="text-[0.8125rem]">
                {s.views !== null ? `${countText(s.views, "view")}, ` : ""}
                <MetricValue
                  value={s.lift.value}
                  status={s.lift.status}
                  unit={s.lift.unit}
                  currency={s.lift.currency ?? null}
                  classification={s.lift.classification}
                  reason={s.lift.reason}
                  realm={null}
                />{" "}
                its usual views{usual !== null ? ` of ${count(usual)}` : ""}
              </p>
              <div
                className="mos-why-meter"
                style={{ "--at": liftAt(s.lift.value) } as CSSProperties}
                aria-hidden="true"
              />
              {facts.length ? (
                <p className="mos-why-chips">
                  {facts.map((f) => (
                    <span key={f}>{f}</span>
                  ))}
                </p>
              ) : null}
              {s.why.length ? (
                <ul className="mos-why-list">
                  {s.why.map((w) => (
                    <li key={w.trait}>{w.text}</li>
                  ))}
                </ul>
              ) : (
                <p className="mos-why-note">
                  Nothing stood out next to this account&apos;s other videos.
                </p>
              )}
              <p className="mos-why-note">
                What stood out, not proof of why it worked.
              </p>
            </div>
            {chart && chart.bars.length > 1 ? (
              <figure className="flex flex-col gap-1.5">
                <figcaption className="text-[0.8125rem] font-medium">
                  @{s.handle}&apos;s last {chart.bars.length} videos
                </figcaption>
                <div
                  className="mos-bars"
                  style={
                    chart.usual
                      ? ({ "--usual": chart.usual } as CSSProperties)
                      : undefined
                  }
                  role="img"
                  aria-label={`Views of @${s.handle}'s last ${chart.bars.length} videos: ${chart.bars.map((b) => count(b.views)).join(", ")}${usual !== null ? `; usual ${count(usual)}` : ""}.`}
                >
                  {chart.bars.map((b) => (
                    <span
                      key={b.id}
                      className="mos-col"
                      data-standout={b.standout ? "" : undefined}
                      data-chosen={b.id === s.id ? "" : undefined}
                      style={{ "--h": b.h } as CSSProperties}
                    />
                  ))}
                  {chart.usual ? (
                    <span className="mos-bars-usual">
                      <span>
                        usual {usual !== null ? shortCount(usual) : ""}
                      </span>
                    </span>
                  ) : null}
                </div>
                <span className="mos-bars-axis" aria-hidden="true">
                  <span>Older</span>
                  <span>Newest</span>
                </span>
              </figure>
            ) : null}
          </div>
          {canWrite ? (
            <div className="flex flex-col gap-2">
              {s.status !== "kept" ? (
                <ActionForm
                  action={saveHook.bind(null, org, brand, s.id)}
                  submitLabel="Save this opening line"
                  className="flex flex-col gap-3"
                >
                  <Field
                    id={`rd-line-${s.id}`}
                    label="Your version of the line"
                    hint="Change it to fit your business before you save it."
                  >
                    <Input
                      id={`rd-line-${s.id}`}
                      name="text"
                      maxLength={MAX_HOOK}
                      defaultValue={hookFrom(s.opening_line)}
                      required
                    />
                  </Field>
                </ActionForm>
              ) : null}
              {s.status !== "dismissed" ? (
                <ActionForm
                  action={decideSpark.bind(null, org, brand, s.id, "dismissed")}
                  submitLabel="Not useful"
                  variant="secondary"
                />
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function HookPlanner({
  hooks,
  org,
  brand,
  canMake,
  canWrite,
}: {
  hooks: Hook[];
  org: string;
  brand: string;
  canMake: boolean;
  canWrite: boolean;
}) {
  const formId = "rd-week";
  return (
    <>
      <ul className="mos-lines" data-testid="radar-hooks">
        {hooks.map((h, i) => (
          <li key={h.id} className="mos-lines-row">
            {canMake ? (
              <input
                id={`rd-hook-${h.id}`}
                type="checkbox"
                name="hook"
                value={h.id}
                form={formId}
                defaultChecked={i < WEEK}
                className="shrink-0"
              />
            ) : (
              <span aria-hidden="true" />
            )}
            <label htmlFor={`rd-hook-${h.id}`} className="min-w-0">
              <span className="mos-lines-text">&ldquo;{h.text}&rdquo;</span>
              <span className="mos-lines-meta wrap-anywhere">
                {h.pattern !== h.text ? `Pattern: ${h.pattern} · ` : ""}
                {h.came_from}
              </span>
            </label>
            <span className="flex items-center gap-3">
              <span className="mos-lines-num text-fg-muted">
                {h.uses
                  ? `Used in ${countOf(h.uses, "video")}`
                  : "Not used yet"}
              </span>
              {canWrite ? (
                <ActionForm
                  action={deleteHook.bind(null, org, brand, h.id)}
                  submitLabel="Remove"
                  variant="danger-quiet"
                  size="sm"
                />
              ) : null}
            </span>
          </li>
        ))}
      </ul>
      {canMake ? (
        <div className="flex flex-col gap-3 border-t border-border pt-3">
          <p className="text-[0.8125rem] font-medium">
            Your next {WEEK} videos
          </p>
          <WeekStrip
            form={formId}
            lines={hooks.map((h) => ({ id: h.id, text: h.text }))}
            initial={hooks.slice(0, WEEK).map((h) => h.id)}
          />
          <ActionForm
            id={formId}
            action={planWeek.bind(null, org, brand)}
            submitLabel={`Plan my next ${WEEK} videos`}
            className="flex flex-col gap-3"
          >
            <Field
              id="rd-topic"
              label="What the videos are about"
              hint={`Tick up to ${WEEK} lines above. Each video opens on one, in turn, and your AI director writes the scenes.`}
            >
              <Input
                id="rd-topic"
                name="topic"
                maxLength={200}
                required
                placeholder="For example, monsoon trips to Kerala"
              />
            </Field>
          </ActionForm>
        </div>
      ) : null}
    </>
  );
}

function AccountItem({
  a,
  org,
  brand,
  zone,
  canWrite,
}: {
  a: Account;
  org: string;
  brand: string;
  zone: string;
  canWrite: boolean;
}) {
  return (
    <li className="mos-thumb-row">
      <span className="mos-thumb" data-channel={a.platform}>
        <ChannelIcon channel={a.platform} />
      </span>
      <span className="min-w-0">
        <span className="flex flex-wrap items-center gap-2">
          <span className="mos-thumb-title">@{a.handle}</span>
          <Badge tone="neutral">{sourceText(a.source)}</Badge>
          {a.status === "paused" ? <Badge tone="neutral">Paused</Badge> : null}
          {a.data_realm === "demo" ? (
            <Badge tone="warning">Demo data</Badge>
          ) : null}
        </span>
        <span className="mos-thumb-meta">
          {platformName(a.platform)} ·{" "}
          {countText(a.followers, "follower") ?? "Followers not shared"} ·{" "}
          {a.read_at
            ? `Last read ${dateTime(a.read_at, zone)}`
            : "Not read yet"}
        </span>
        {a.read_problem ? (
          <span className="mos-thumb-meta">{a.read_problem}</span>
        ) : null}
      </span>
      {canWrite ? (
        <span className="flex flex-wrap justify-end gap-2">
          {a.status === "active" ? (
            <ActionForm
              action={readAccount.bind(null, org, brand, a.id)}
              submitLabel="Read again"
              variant="secondary"
              size="sm"
            />
          ) : null}
          <ActionForm
            action={pauseAccount.bind(
              null,
              org,
              brand,
              a.id,
              a.status === "active",
            )}
            submitLabel={a.status === "active" ? "Pause" : "Watch again"}
            variant="secondary"
            size="sm"
          />
        </span>
      ) : (
        <span />
      )}
    </li>
  );
}
