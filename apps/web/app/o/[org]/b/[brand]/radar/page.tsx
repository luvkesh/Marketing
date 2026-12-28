import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { MAX_HOOK, RADAR_LINE, RADAR_NAME, WEEK, countText, hookFrom, liftTone, platformName, sourceText } from "@/lib/radar";
import { can, rightsIn } from "@/lib/roles";
import { dateOnly, dateTime } from "@/lib/when";

import { decideSpark, deleteHook, pauseAccount, planWeek, readAccount, saveHook, watchAccount, watchFromLists } from "./actions";

type SparkOut = components["schemas"]["RadarSparkOut"];
type MetricLike = Pick<SparkOut["lift"], "value" | "status" | "unit" | "currency" | "classification" | "reason">;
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
  searchParams: Promise<{ show?: string }>;
}) {
  const { org, brand } = await params;
  const { show } = await searchParams;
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
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-hooks", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/radar-accounts", { params: { path } }).then(data),
    brandTimeZone(org, brand),
  ]);
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "knowledge.write");
  const canMake = can(rights, "creative.write");
  return (
    <>
      <PageHeader title={RADAR_NAME} description={RADAR_LINE} />
      <Disclosure label={`How ${RADAR_NAME} works`} openLabel="Hide how it works" className="mb-4">
        <div className="flex max-w-2xl flex-col gap-2 text-[0.8125rem] text-fg-muted">
          <p>
            Watch public accounts in your field: creators, competitors, or any business account you admire. Each video&apos;s
            views are compared with the middle of that same account&apos;s other videos, so a small account&apos;s hit counts as
            much as a big one&apos;s. A video at 3 times its usual views or more is taking off.
          </p>
          <p>
            For each one you see what was different about it next to that account&apos;s other videos: its opening line, its
            length, how much people commented. That is what stood out, not proof of why it worked. Videos less than a day
            old, or without view counts, are left out rather than guessed.
          </p>
          <p>
            Save the opening lines worth borrowing, then have your AI director plan your next {WEEK} videos on them, in your own
            words and brand. Counts come from the platform itself; nothing is copied from anyone&apos;s video.
          </p>
        </div>
      </Disclosure>

      {canWrite ? (
        <Card className="mb-4 flex flex-col gap-3">
          <h2 className="font-medium">Watch an account</h2>
          <ActionForm action={watchAccount.bind(null, org, brand)} submitLabel="Watch" resetOnSuccess className="flex flex-col gap-3">
            <Field id="rd-handle" label="Handle" hint="A public business or creator account, for example @goa_trips.">
              <Input id="rd-handle" name="handle" maxLength={31} required />
            </Field>
            <Disclosure keepMounted label="More options" openLabel="Fewer options">
              <div className="flex flex-col gap-3 pt-2">
                <Field id="rd-platform" label="Platform">
                  <Select id="rd-platform" name="platform" defaultValue="instagram">
                    <option value="instagram">Instagram</option>
                    <option value="youtube">YouTube</option>
                  </Select>
                </Field>
                <label htmlFor="rd-demo" className="flex items-center gap-2 text-[0.8125rem]">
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
        </Card>
      ) : null}

      <section aria-labelledby="rd-sparks" className="mb-6">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 id="rd-sparks" className="font-medium">
            Taking off
          </h2>
          <nav aria-label="Which videos" className="mos-segmented">
            {keptOnly ? <Link href={`${base}/radar`}>All</Link> : <span aria-current="page">All</span>}
            {keptOnly ? <span aria-current="page">Saved from</span> : <Link href={`${base}/radar?show=kept`}>Saved from</Link>}
          </nav>
        </div>
        {sparks.length === 0 ? (
          <Card>
            <EmptyState title={keptOnly ? "No saved lines from videos yet" : "Nothing taking off yet"}>
              {accounts.length === 0
                ? "Watch a few accounts in your field to see which of their videos break out."
                : "None of the accounts you watch has a video far above its usual views right now."}
            </EmptyState>
          </Card>
        ) : (
          <ul className="flex flex-col gap-3" data-testid="sparks">
            {sparks.map((s) => (
              <SparkItem key={s.id} s={s} org={org} brand={brand} zone={zone} canWrite={canWrite} />
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="rd-hooks" className="mb-6">
        <h2 id="rd-hooks" className="mb-3 font-medium">
          Your opening lines
        </h2>
        <Card className="flex flex-col gap-3">
          {hooks.length === 0 ? (
            <p className="text-[0.8125rem] text-fg-muted">
              Save an opening line from a video that is taking off, or write your own, to build your next videos on.
            </p>
          ) : (
            <HookPlanner hooks={hooks} org={org} brand={brand} canMake={canMake} canWrite={canWrite} />
          )}
          {canWrite ? (
            <Disclosure label="Write an opening line yourself" openLabel="Hide">
              <ActionForm action={saveHook.bind(null, org, brand, null)} submitLabel="Save the line" resetOnSuccess className="flex flex-col gap-3 pt-2">
                <Field id="rd-own" label="Opening line" hint={`What is said or shown in the first seconds, at most ${MAX_HOOK} characters.`}>
                  <Input id="rd-own" name="text" maxLength={MAX_HOOK} required />
                </Field>
              </ActionForm>
            </Disclosure>
          ) : null}
        </Card>
      </section>

      <section aria-labelledby="rd-accounts">
        <h2 id="rd-accounts" className="mb-3 font-medium">
          Accounts you watch
        </h2>
        {accounts.length === 0 ? (
          <Card>
            <EmptyState title="No accounts yet">Watch an account above, or bring in your creators and competitors.</EmptyState>
          </Card>
        ) : (
          <ul className="flex flex-col gap-2" data-testid="radar-accounts">
            {accounts.map((a) => (
              <AccountItem key={a.id} a={a} org={org} brand={brand} zone={zone} canWrite={canWrite} />
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function SparkItem({ s, org, brand, zone, canWrite }: { s: Spark; org: string; brand: string; zone: string; canWrite: boolean }) {
  const counts = [countText(s.views, "view"), countText(s.likes, "like"), countText(s.comments, "comment")].filter(
    (c): c is string => c !== null,
  );
  return (
    <li>
      <Card className="flex flex-col gap-2" data-testid="spark">
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <Badge tone={liftTone(s.lift.value)}>
            <MetricValue
              value={s.lift.value}
              status={s.lift.status}
              unit={s.lift.unit}
              currency={s.lift.currency ?? null}
              classification={s.lift.classification}
              reason={s.lift.reason}
              realm={null}
            />{" "}
            its usual views
          </Badge>
          <span className="min-w-0 text-fg-muted wrap-anywhere">
            @{s.handle} on {platformName(s.platform)}, {dateOnly(s.posted_at, zone)}
          </span>
          {s.status === "kept" ? <Badge tone="success">Line saved</Badge> : null}
          {s.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        <p className="font-medium wrap-anywhere">&ldquo;{s.opening_line}&rdquo;</p>
        <p className="text-[0.8125rem] text-fg-muted">
          {[...counts, s.duration_seconds !== null ? `${s.duration_seconds} s long` : null].filter(Boolean).join(" · ")}
          {s.permalink ? (
            <>
              {" · "}
              <a className="text-accent hover:underline" href={s.permalink} target="_blank" rel="noreferrer noopener">
                Open on {platformName(s.platform)}
              </a>
            </>
          ) : null}
        </p>
        {s.why.length ? (
          <div className="text-[0.8125rem]">
            <p className="font-medium">What was different</p>
            <ul className="list-disc pl-5 text-fg-muted">
              {s.why.map((w) => (
                <li key={w.trait}>{w.text}</li>
              ))}
            </ul>
          </div>
        ) : null}
        {canWrite ? (
          <div className="flex flex-wrap gap-2 border-t border-border pt-2">
            {s.status !== "kept" ? (
              <ActionForm action={saveHook.bind(null, org, brand, s.id)} submitLabel="Save this opening line" className="flex basis-full flex-col gap-3">
                <Field id={`rd-line-${s.id}`} label="Your version of the line" hint="Change it to fit your business before you save it.">
                  <Input id={`rd-line-${s.id}`} name="text" maxLength={MAX_HOOK} defaultValue={hookFrom(s.opening_line)} required />
                </Field>
              </ActionForm>
            ) : null}
            {s.status !== "dismissed" ? (
              <ActionForm action={decideSpark.bind(null, org, brand, s.id, "dismissed")} submitLabel="Not useful" variant="secondary" />
            ) : null}
          </div>
        ) : null}
      </Card>
    </li>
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
      <ul className="flex flex-col gap-2" data-testid="radar-hooks">
        {hooks.map((h, i) => (
          <li key={h.id} className="flex flex-wrap items-start gap-2 border-b border-border pb-2 text-[0.8125rem] last:border-b-0">
            {canMake ? (
              <input
                id={`rd-hook-${h.id}`}
                type="checkbox"
                name="hook"
                value={h.id}
                form={formId}
                defaultChecked={i < WEEK}
                className="mt-1 shrink-0"
              />
            ) : null}
            <label htmlFor={`rd-hook-${h.id}`} className="flex min-w-0 flex-1 flex-col">
              <span className="font-medium wrap-anywhere">&ldquo;{h.text}&rdquo;</span>
              <span className="text-fg-muted wrap-anywhere">
                {h.pattern !== h.text ? `Pattern: ${h.pattern} · ` : ""}
                {h.came_from}
                {h.uses ? ` · used in ${h.uses} video${h.uses === 1 ? "" : "s"}` : ""}
              </span>
            </label>
            {canWrite ? (
              <ActionForm action={deleteHook.bind(null, org, brand, h.id)} submitLabel="Remove" variant="danger-quiet" size="sm" />
            ) : null}
          </li>
        ))}
      </ul>
      {canMake ? (
        <ActionForm
          id={formId}
          action={planWeek.bind(null, org, brand)}
          submitLabel={`Plan my next ${WEEK} videos`}
          className="flex flex-col gap-3 border-t border-border pt-3"
        >
          <Field
            id="rd-topic"
            label="What the videos are about"
            hint={`Tick up to ${WEEK} lines above. Each video opens on one, in turn, and your AI director writes the scenes.`}
          >
            <Input id="rd-topic" name="topic" maxLength={200} required placeholder="For example, monsoon trips to Kerala" />
          </Field>
        </ActionForm>
      ) : null}
    </>
  );
}

function AccountItem({ a, org, brand, zone, canWrite }: { a: Account; org: string; brand: string; zone: string; canWrite: boolean }) {
  return (
    <li>
      <Card className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
        <span className="min-w-0 font-medium wrap-anywhere">@{a.handle}</span>
        <span className="text-fg-muted">{platformName(a.platform)}</span>
        <Badge tone="neutral">{sourceText(a.source)}</Badge>
        {a.status === "paused" ? <Badge tone="neutral">Paused</Badge> : null}
        {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        <span className="text-fg-muted">
          {countText(a.followers, "follower") ?? "Followers not shared"} ·{" "}
          {a.read_at ? `Last read ${dateTime(a.read_at, zone)}` : "Not read yet"}
        </span>
        {a.read_problem ? <span className="basis-full text-fg-muted">{a.read_problem}</span> : null}
        {canWrite ? (
          <div className="ml-auto flex flex-wrap gap-2">
            {a.status === "active" ? (
              <ActionForm action={readAccount.bind(null, org, brand, a.id)} submitLabel="Read again" variant="secondary" size="sm" />
            ) : null}
            <ActionForm
              action={pauseAccount.bind(null, org, brand, a.id, a.status === "active")}
              submitLabel={a.status === "active" ? "Pause" : "Watch again"}
              variant="secondary"
              size="sm"
            />
          </div>
        ) : null}
      </Card>
    </li>
  );
}
