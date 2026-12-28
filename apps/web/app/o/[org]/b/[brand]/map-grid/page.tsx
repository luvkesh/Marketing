import type { CSSProperties } from "react";

import { Badge, Button, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { MoreFields } from "@/components/more-fields";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { GRID_SIZES, SPACINGS, band, failure, sentence, short, spacingLabel, where } from "@/lib/map-grid";
import { can, rightsIn } from "@/lib/roles";

import { pickPlace, saveSetup, startCheck } from "./actions";

type Value = Pick<components["schemas"]["MetricValue"], "status" | "value" | "reason">;

// `checked_on` is the business's own day: shown as that date, not shifted by a zone.
const day = (value: string) =>
  new Date(`${value.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });

/** Google's credit, as its Places policies ask when its results are shown without a map. */
function Credit() {
  return (
    <p className="text-[0.75rem] text-fg-muted">
      Results from{" "}
      <span className="mos-mapgrid-credit" translate="no">
        Google Maps
      </span>
    </p>
  );
}

/** A made-up 5 by 5 grid for the set-up picture, labelled Sample: first at the shop, lower further out. */
const SAMPLE_GRID: (number | null)[] = [9, 7, 6, 8, 14, 5, 3, 2, 4, 9, 4, 2, 1, 2, 6, 6, 3, 2, 3, 8, 12, 8, 5, 7, null];

function sampleBand(n: number | null): string {
  if (n === null) return "out";
  return n <= 3 ? "top" : n <= 10 ? "mid" : "low";
}

function Number_({ label, value, unit }: { label: string; value: Value; unit?: string }) {
  return (
    <div className="flex flex-col gap-1" data-testid="map-grid-number">
      <span className="text-[0.8125rem] text-fg-muted">{label}</span>
      <span className="text-[1.5rem] font-semibold tabular-nums">
        {value.status === "ok" ? `${value.value}${unit ?? ""}` : "Not known"}
      </span>
      {value.status !== "ok" && value.reason ? <span className="text-[0.75rem] text-fg-muted">{value.reason}</span> : null}
    </div>
  );
}

/**
 * Map Grid (backlog "Map Grid"): where the business comes in Google's local results for one
 * search word at each point of a grid round its shop. Plain squares, no map (Google's terms);
 * every number is an estimate from Google's Places search, not what each person sees.
 */
export default async function MapGrid({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const here = `/o/${org}/b/${brand}/map-grid`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand };
  const base = "/api/v1/orgs/{org_id}/brands/{brand_id}" as const;
  const [setup, checks, me] = await Promise.all([
    client.GET(`${base}/map-grid/setup`, { params: { path } }).then((r) => data(r)),
    client.GET(`${base}/map-grid-checks`, { params: { path, query: { limit: 60 } } }).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(rightsIn(me, org), "knowledge.write");
  const word = setup.keywords.find((k) => k.toLowerCase() === (query.word ?? "").toLowerCase()) ?? setup.keywords[0] ?? null;
  const forWord = checks.filter((c) => word !== null && c.keyword.toLowerCase() === word.toLowerCase());
  const latest = forWord[0] ?? null;
  const detail = latest
    ? await client
        .GET(`${base}/map-grid-checks/{check_id}`, { params: { path: { ...path, check_id: latest.id } } })
        .then((r) => data(r))
    : null;
  const point = detail?.cells.find((c) => c.id === query.point) ?? null;
  const ahead =
    point && point.top_place_ids.length
      ? await client
          .GET(`${base}/map-grid-points/{point_id}/ahead`, { params: { path: { ...path, point_id: point.id } } })
          .then((r) => r.data ?? null)
      : null;
  const findRealm = setup.live ? "live" : "demo";
  const found =
    canWrite && query.find && query.find.trim().length >= 2
      ? await client
          .POST(`${base}/map-grid/find`, { params: { path }, body: { query: query.find.trim(), realm: findRealm } })
          .then((r) => r.data ?? null)
      : null;
  const link = (more: Record<string, string>) => {
    const p = new URLSearchParams({ ...(word ? { word } : {}), ...more });
    return `${here}?${p.toString()}`;
  };
  const mid = detail ? Math.floor(detail.size / 2) : 0;
  const demo = detail?.data_realm === "demo";
  const ready = setup.keywords.length > 0;

  const settings = (
        <section aria-label="Settings" className="grid gap-4 @[52rem]/main:grid-cols-2">
          <Card className="flex flex-col gap-3" data-testid="map-grid-place">
            <h2 className="font-semibold">Your business on Google</h2>
            <p className="text-[0.875rem] text-fg-muted">
              {setup.place_id ? "Picked. Search again to change it." : "Search for your business by name and town, then pick it."}
            </p>
            <form method="get" action={here} className="flex flex-wrap items-end gap-2">
              {word ? <input type="hidden" name="word" value={word} /> : null}
              <Field id="map-grid-find" label="Business name and town">
                <Input id="map-grid-find" name="find" defaultValue={query.find ?? ""} minLength={2} maxLength={200} required />
              </Field>
              <Button type="submit" variant="secondary">
                Search Google
              </Button>
            </form>
            {found ? (
              found.candidates.length ? (
                <ul className="flex flex-col gap-2" data-testid="map-grid-candidates">
                  {found.candidates.map((c) => (
                    <li key={c.place_id} className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[0.875rem]">
                        <span className="font-medium">{c.name}</span>
                        <span className="block text-fg-muted">{c.address}</span>
                      </span>
                      <ActionForm
                        action={pickPlace.bind(null, org, brand, c.place_id)}
                        submitLabel={setup.place_id === c.place_id ? "Picked" : "This is us"}
                        variant="secondary"
                      />
                    </li>
                  ))}
                  <li>
                    <Credit />
                  </li>
                </ul>
              ) : (
                <p className="text-[0.875rem] text-fg-muted">Google found nothing by that name. Try the name on your shop sign.</p>
              )
            ) : null}
          </Card>
          <Card className="flex flex-col gap-3">
            <h2 className="font-semibold">Words and grid</h2>
            <ActionForm action={saveSetup.bind(null, org, brand)} submitLabel="Save">
              <Field id="map-grid-keywords" label="Words customers search" hint="One per line, up to five. Leave your own name out.">
                <Textarea id="map-grid-keywords" name="keywords" rows={4} defaultValue={setup.keywords.join("\n")} />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field id="map-grid-size" label="Grid size">
                  <Select id="map-grid-size" name="size" defaultValue={String(setup.size)}>
                    {GRID_SIZES.map((n) => (
                      <option key={n} value={n}>
                        {n} by {n} ({n * n} points)
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="map-grid-spacing" label="Distance between points">
                  <Select id="map-grid-spacing" name="spacing_m" defaultValue={String(setup.spacing_m)}>
                    {SPACINGS.map((m) => (
                      <option key={m} value={m}>
                        {spacingLabel(m)}
                      </option>
                    ))}
                  </Select>
                </Field>
              </div>
              <p className="text-[0.8125rem] text-fg-muted">
                The grid reaches {where(Math.floor(setup.size / 2) * setup.spacing_m, 0).replace(" north", "")} from your shop
                each way.
              </p>
            </ActionForm>
          </Card>
        </section>
  );
  return (
    <>
      <PageHeader
        title="Map Grid"
        description="Where you come on Google Maps, street by street around your shop, for the words customers search. Each square is an estimate."
      />
      {detail?.status === "running" ? <PollRefresh seconds={5} /> : null}

      {!setup.live ? (
        <Card className="mb-4" data-testid="map-grid-not-connected">
          <p className="text-[0.875rem]">
            Google Maps is not set up for AutoGrow X yet, so checks use test data for now. Once it is, the same page checks
            with Google.
          </p>
        </Card>
      ) : null}

      {setup.keywords.length > 1 ? (
        <nav aria-label="Search words" className="mos-segmented mb-4">
          {setup.keywords.map((k) => (
            <Link
              key={k}
              href={`${here}?${new URLSearchParams({ word: k }).toString()}`}
              aria-current={k === word ? "page" : undefined}
            >
              {k}
            </Link>
          ))}
        </nav>
      ) : null}

      <section aria-label="Latest check" className="mb-6 flex flex-col gap-4">
        {!ready ? (
          <Card className="flex flex-col items-center gap-5 sm:flex-row">
            <div className="flex w-full max-w-[13rem] shrink-0 flex-col gap-2" aria-hidden="true">
              <span className="mos-tag self-start" data-tone="demo">
                Sample
              </span>
              <div className="mos-mapgrid" style={{ "--size": 5 } as CSSProperties}>
                {SAMPLE_GRID.map((n, i) => (
                  <i key={i} className="mos-mapgrid-cell not-italic" data-band={sampleBand(n)} data-centre={i === 12 ? "true" : undefined}>
                    {n ?? "–"}
                  </i>
                ))}
              </div>
            </div>
            <div className="flex min-w-0 flex-col gap-2">
              <h2 className="text-[1.125rem] font-semibold">Set up Map Grid first</h2>
              <p className="text-sm text-fg-muted">
                Pick your business on Google and add the words customers search, such as &quot;travel agent&quot;. Then check
                where you come round your shop.
              </p>
            </div>
          </Card>
        ) : (
          <Card className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-[1.125rem] font-semibold">&quot;{word}&quot;</h2>
              {detail ? <span className="text-[0.875rem] text-fg-muted">Checked {day(detail.checked_on)}</span> : null}
              {demo ? <Badge tone="warning">Test data</Badge> : null}
              {detail?.status === "running" ? <Badge tone="info">Checking…</Badge> : null}
            </div>
            {canWrite && word ? (
              <div className="flex flex-wrap gap-3">
                {setup.live && setup.place_id ? (
                  <ActionForm action={startCheck.bind(null, org, brand, word, "live")} submitLabel="Check now" pendingLabel="Starting…" />
                ) : null}
                <ActionForm
                  action={startCheck.bind(null, org, brand, word, "demo")}
                  submitLabel="Try with test data"
                  variant={setup.live && setup.place_id ? "secondary" : "primary"}
                  pendingLabel="Checking…"
                />
              </div>
            ) : null}
            {detail && detail.summary.top3.status === "ok" ? (
              <p className="text-[1.375rem] font-semibold leading-snug" data-testid="map-grid-headline">
                In Google&apos;s top 3 at {detail.summary.top3.value} of {detail.summary.points} spots around your shop
              </p>
            ) : null}
            {detail === null ? (
              <EmptyState title="No check for this word yet">Press the button above to see the grid.</EmptyState>
            ) : (
              <div className="flex flex-col gap-5 @[52rem]/main:flex-row">
                <div className="flex flex-col gap-2">
                  <div
                    className="mos-mapgrid"
                    style={{ "--size": detail.size } as CSSProperties}
                    role="list"
                    aria-label={`Your position for "${detail.keyword}" at ${detail.cells.length} points, ${spacingLabel(detail.spacing_m)} apart, north at the top`}
                    data-testid="map-grid"
                  >
                    {detail.cells.map((c) => (
                      <Link
                        key={c.id}
                        role="listitem"
                        href={link({ point: c.id })}
                        scroll={false}
                        className="mos-mapgrid-cell"
                        data-band={band(c)}
                        data-centre={c.row === mid && c.col === mid ? "true" : undefined}
                        aria-current={c.id === point?.id ? "true" : undefined}
                        aria-label={sentence(c, c.north_m, c.east_m)}
                        title={sentence(c, c.north_m, c.east_m)}
                        data-testid="map-grid-cell"
                      >
                        {short(c)}
                      </Link>
                    ))}
                  </div>
                  <div className="mos-mapgrid-legend" aria-hidden="true">
                    <span>
                      <i className="mos-mapgrid-cell" data-band="top" /> Top 3
                    </span>
                    <span>
                      <i className="mos-mapgrid-cell" data-band="mid" /> 4 to 10
                    </span>
                    <span>
                      <i className="mos-mapgrid-cell" data-band="low" /> 11 or lower
                    </span>
                    <span>
                      <i className="mos-mapgrid-cell" data-band="out" /> Not listed
                    </span>
                    <span>
                      <i className="mos-mapgrid-cell" data-band="none" /> Not asked
                    </span>
                  </div>
                  <Credit />
                </div>
                <div className="flex min-w-0 flex-1 flex-col gap-4">
                  <div className="grid grid-cols-2 gap-4">
                    <Number_ label={`In the top 3 (of ${detail.summary.points} points)`} value={detail.summary.top3} />
                    <Number_ label="Share of points in the top 3" value={detail.summary.top3_share} unit="%" />
                    <Number_ label="Average position where listed" value={detail.summary.average_position} />
                    <Number_ label="Points where you are listed" value={detail.summary.found} />
                  </div>
                  {detail.reason ? <p className="text-[0.875rem] text-danger">{failure(detail.reason)}</p> : null}
                  {point ? (
                    <div className="mos-liquid rounded-[18px] p-4" data-testid="map-grid-point">
                      <p className="font-semibold">{sentence(point, point.north_m, point.east_m)}</p>
                      {point.status === "failed" ? (
                        <p className="text-[0.875rem] text-fg-muted">{failure(point.reason)}</p>
                      ) : null}
                      {ahead && ahead.places.length ? (
                        <>
                          <p className="mt-2 text-[0.8125rem] text-fg-muted">First on Google here:</p>
                          <ol className="mt-1 flex flex-col gap-1 text-[0.875rem]">
                            {ahead.places.map((p) => (
                              <li key={p.place_id}>
                                {p.position}. {p.name || "A place Google did not name"}
                                {p.own ? " (you)" : ""}
                              </li>
                            ))}
                          </ol>
                          <Credit />
                        </>
                      ) : null}
                    </div>
                  ) : (
                    <p className="text-[0.875rem] text-fg-muted">Tap a square to see who comes first there.</p>
                  )}
                </div>
              </div>
            )}
          </Card>
        )}
      </section>

      {forWord.length > 1 ? (
        <Disclosure label={`Earlier checks (${forWord.length - 1})`} openLabel="Hide earlier checks">
          <ul className="flex flex-col gap-2 pt-2 text-[0.875rem]" data-testid="map-grid-history">
            {forWord.slice(1).map((c) => (
              <li key={c.id} className="flex flex-wrap gap-2">
                <span>{day(c.checked_on)}</span>
                <span className="text-fg-muted">
                  {c.summary.top3.status === "ok" ? `Top 3 at ${c.summary.top3.value} of ${c.summary.points} points` : "Not known"}
                </span>
                {c.data_realm === "demo" ? <Badge tone="warning">Test data</Badge> : null}
              </li>
            ))}
          </ul>
        </Disclosure>
      ) : null}

      {canWrite ? (
        ready ? (
          <MoreFields label="Change the business or words" className="mt-6">
            {settings}
          </MoreFields>
        ) : (
          <div className="mt-6">{settings}</div>
        )
      ) : null}

      <div className="mt-6">
        <Disclosure label="How this works" openLabel="Hide how this works">
          <div className="flex max-w-2xl flex-col gap-2 pt-2 text-[0.8125rem] text-fg-muted">
            <p>
              At each square, AutoGrow X asks Google&apos;s own Places search for your word, leaning the search to that spot,
              and notes where your business comes in the list. Google lists up to 60 places; &quot;60+&quot; means you were not
              among them.
            </p>
            <p>
              The Maps app also weighs each person&apos;s history and exact location, so people can see a different order.
              Read the grid as a guide to where you are strong and weak, not an exact score.
            </p>
            <p>
              Only Google&apos;s place IDs and your positions are kept. Names of the places ahead of you are read from Google
              when you open a square and are not saved. Nothing is read from Google Maps pages.
            </p>
          </div>
        </Disclosure>
      </div>
    </>
  );
}
