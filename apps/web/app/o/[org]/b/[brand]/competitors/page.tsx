import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, SiteLogo } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ConfirmAction } from "@/components/confirm-action";
import { brandTimeZone } from "@/lib/brand-time";
import { changeSummary, countsLine, readingProblem } from "@/lib/competitors";
import { competitorLogoPath, logoSourcesOf } from "@/lib/onboarding";
import { can, rightsIn } from "@/lib/roles";
import { dateTime } from "@/lib/when";
import { api, data } from "@/lib/api";
import { formatMinor } from "@/lib/money";

import {
  addCompetitor,
  addWatch,
  changeCompetitor,
  checkNow,
  decideChange,
  removeCompetitor,
  setWatchStatus,
} from "./actions";
import { WatchTarget } from "./watch-target";

const KIND_LABEL: Record<string, string> = {
  page: "Web page",
  instagram: "Instagram",
  ad_link: "Ad",
};

/**
 * Competitors (backlog EG.1): what the brand watches about its competitors (pages and
 * their prices, Instagram accounts, ads pasted from the public ad libraries) and the
 * changes found in code between readings.
 */
export default async function Competitors({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const client = await api(`/o/${org}/b/${brand}/competitors`);
  const path = { org_id: org, brand_id: brand };
  // One round of reads at once: none depends on another.
  const [competitors, watches, changes, me, zone] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/competitor-watches", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/competitor-changes", { params: { path, query: { limit: 100 } } })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
    brandTimeZone(org, brand),
  ]);
  // Viewers and approvers read this page: the controls are for people who may change it.
  const canWrite = can(rightsIn(me, org), "knowledge.write");
  const canEditCompetitors = can(rightsIn(me, org), "catalog.write");
  // How each page or account stands now: its newest reading says whether it is still being
  // read (the time a reading was asked for is not the time it was read).
  const latest = new Map(
    await Promise.all(
      watches
        .filter((w) => w.kind !== "ad_link")
        .map(async (w) => {
          const r = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/competitor-watches/{watch_id}/snapshots", {
            params: { path: { ...path, watch_id: w.id }, query: { limit: 1 } },
          });
          return [w.id, r.data?.[0] ?? null] as const;
        }),
    ),
  );
  const readState = (w: (typeof watches)[number]): string => {
    if (w.kind === "ad_link") return `Saved ${dateTime(w.created_at, zone)}`;
    const snap = latest.get(w.id) ?? null;
    if (snap?.status === "reading") return "Being read";
    if (snap?.status === "failed") return `The last reading did not work. ${readingProblem(snap.reason)}`;
    const at = snap?.read_at ?? null;
    return at ? `Last read ${dateTime(at, zone)}` : "Not read yet";
  };
  const fresh = changes.filter((c) => c.status === "new");
  const kept = changes.filter((c) => c.status === "kept");
  // What the newest reading found, so the first reading is not invisible: the page's title
  // and a few prices, or the account's counts.
  const reading = (w: (typeof watches)[number]): string | null => {
    const snap = latest.get(w.id) ?? null;
    if (!snap || snap.status !== "read") return null;
    const parts: string[] = [];
    if (snap.title) parts.push(snap.title);
    if (snap.prices.length) {
      const shown = snap.prices.slice(0, 3).map((p) => formatMinor(p.amount_minor, p.currency));
      parts.push(`prices ${shown.join(", ")}${snap.prices.length > 3 ? ` and ${snap.prices.length - 3} more` : ""}`);
    }
    const counts = countsLine(snap.counts);
    if (counts) parts.push(counts);
    return parts.length ? `Last reading: ${parts.join(" · ")}` : null;
  };
  const byWatch = new Map(watches.map((w) => [w.id, w]));
  const nameOf = new Map(competitors.map((c) => [c.id, c.name]));

  return (
    <>
      <PageHeader
        title="Competitors"
        description="See what your competitors charge, post and advertise, and what changed. Pages are read once a day at most, and only where the site allows it."
      />

      <section aria-label="What changed" className="mb-8">
        <h2 className="mb-2 font-medium">What changed</h2>
        {fresh.length === 0 ? (
          <Card>
            <EmptyState title="Nothing new">
              Changes show here after a check finds something different from the last reading.
            </EmptyState>
          </Card>
        ) : (
          <div className="flex flex-col gap-2">
            {fresh.map((c) => {
              const w = byWatch.get(c.watch_id);
              return (
                <Card key={c.id} data-testid="competitor-change">
                  <div className="flex flex-wrap items-baseline gap-2">
                    <span className="min-w-0 font-medium wrap-anywhere">{changeSummary(c)}</span>
                    {c.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
                  </div>
                  <p className="mt-1 text-[0.8125rem] text-fg-muted">
                    {w ? `${nameOf.get(w.competitor_id) ?? "Competitor"} · ${w.label ?? w.target}` : null}
                    {" · "}
                    {dateTime(c.created_at, zone)}
                  </p>
                  {canWrite ? (
                  <div className="mt-2 flex gap-2">
                    <ActionForm
                      action={decideChange.bind(null, org, brand, c.id, "kept")}
                      submitLabel="Keep"
                      variant="secondary"
                    />
                    <ActionForm
                      action={decideChange.bind(null, org, brand, c.id, "dismissed")}
                      submitLabel="Dismiss"
                      variant="secondary"
                    />
                  </div>
                  ) : null}
                </Card>
              );
            })}
          </div>
        )}
        {kept.length > 0 ? (
          <Disclosure label={`Changes you kept (${kept.length})`} openLabel="Hide the changes you kept" className="mt-3">
            <ul className="flex flex-col gap-2 pt-2" data-testid="kept-changes">
              {kept.map((c) => {
                const w = byWatch.get(c.watch_id);
                return (
                  <li key={c.id} className="text-[0.8125rem]">
                    <span className="wrap-anywhere">{changeSummary(c)}</span>
                    {c.data_realm === "demo" ? (
                      <>
                        {" "}
                        <Badge tone="warning">demo</Badge>
                      </>
                    ) : null}
                    <span className="text-fg-muted">
                      {" · "}
                      {w ? `${nameOf.get(w.competitor_id) ?? "Competitor"} · ` : null}
                      {dateTime(c.created_at, zone)}
                    </span>
                  </li>
                );
              })}
            </ul>
          </Disclosure>
        ) : null}
        <p className="mt-2 text-[0.75rem] text-fg-muted">
          Keep a change to keep it listed here; dismiss it to drop it.
        </p>
      </section>

      <section aria-label="What you watch" className="mb-8">
        <h2 className="mb-2 font-medium">What you watch</h2>
        {competitors.length === 0 ? (
          <Card>
            <EmptyState title="No competitors yet">
              Add a competitor and its website below, and the watching starts.
            </EmptyState>
          </Card>
        ) : (
          <div className="flex flex-col gap-3">
            {competitors.map((comp) => {
              const mine = watches.filter((w) => w.competitor_id === comp.id);
              return (
                <Card key={comp.id} data-testid="competitor">
                  <div className="flex items-center gap-3">
                    <SiteLogo sources={logoSourcesOf(comp.domains[0], competitorLogoPath(org, brand, comp.id))} fallback={<Art name="binoculars" size={40} />} />
                    <div className="min-w-0">
                      <h3 className="font-medium">{comp.name}</h3>
                      <p className="text-[0.8125rem] text-fg-muted">
                        {[
                          comp.domains.length ? comp.domains.join(", ") : "No website added",
                          ...(comp.social_handles.instagram ? [`Instagram @${comp.social_handles.instagram}`] : []),
                        ].join(" · ")}
                      </p>
                      {comp.notes ? <p className="text-[0.8125rem] text-fg-muted">{comp.notes}</p> : null}
                    </div>
                  </div>
                  {mine.length === 0 ? (
                    <p className="mt-2 text-[0.8125rem] text-fg-muted">Nothing watched yet.</p>
                  ) : (
                    <ul className="mt-2 divide-y divide-border">
                      {mine.map((w) => (
                        <li
                          key={w.id}
                          className="flex flex-wrap items-center gap-3 py-2 text-[0.8125rem]"
                          data-testid="competitor-watch"
                        >
                          <Badge tone="info">{KIND_LABEL[w.kind] ?? w.kind}</Badge>
                          <span className="min-w-0 flex-1 truncate">{w.label ?? w.target}</span>
                          {w.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
                          {w.status === "paused" ? <Badge tone="neutral">paused</Badge> : null}
                          <span className="text-fg-muted">{readState(w)}</span>
                          {reading(w) ? (
                            <span className="w-full min-w-0 text-[0.75rem] text-fg-muted wrap-anywhere">{reading(w)}</span>
                          ) : null}
                          {canWrite && w.kind !== "ad_link" && w.status === "active" ? (
                            <ActionForm
                              action={checkNow.bind(null, org, brand, w.id)}
                              submitLabel="Check now"
                              variant="secondary"
                              pendingLabel="Reading…"
                            />
                          ) : null}
                          {/* A pasted ad is never read again: there is nothing to pause. */}
                          {canWrite && w.kind !== "ad_link" ? (
                          <ActionForm
                            action={setWatchStatus.bind(
                              null,
                              org,
                              brand,
                              w.id,
                              w.status === "active" ? "paused" : "active",
                            )}
                            submitLabel={w.status === "active" ? "Pause" : "Resume"}
                            variant="secondary"
                          />
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}
                  {canEditCompetitors ? (
                    <Disclosure label="Change or remove" openLabel="Hide" className="mt-2">
                      <div className="flex flex-col gap-3 pt-2">
                        <ActionForm
                          action={changeCompetitor.bind(null, org, brand, comp.id, {
                            social_handles: comp.social_handles,
                            notes: comp.notes ?? null,
                          })}
                          submitLabel="Save"
                          variant="secondary"
                          className="grid gap-3 sm:grid-cols-2"
                        >
                          <Field id={`competitor-name-${comp.id}`} label="Name">
                            <Input id={`competitor-name-${comp.id}`} name="name" required maxLength={200} defaultValue={comp.name} />
                          </Field>
                          <Field id={`competitor-domains-${comp.id}`} label="Websites (comma separated)">
                            <Input
                              id={`competitor-domains-${comp.id}`}
                              name="domains"
                              placeholder="example.com"
                              defaultValue={comp.domains.join(", ")}
                            />
                          </Field>
                          <Field id={`competitor-instagram-${comp.id}`} label="Instagram (optional)">
                            <Input
                              id={`competitor-instagram-${comp.id}`}
                              name="instagram"
                              placeholder="@example"
                              maxLength={100}
                              defaultValue={comp.social_handles.instagram ?? ""}
                            />
                          </Field>
                          <Field id={`competitor-notes-${comp.id}`} label="What they do better or worse than you (optional)">
                            <Input id={`competitor-notes-${comp.id}`} name="notes" maxLength={2000} defaultValue={comp.notes ?? ""} />
                          </Field>
                        </ActionForm>
                        <ConfirmAction
                          action={removeCompetitor.bind(null, org, brand, comp.id)}
                          label="Remove"
                          question={`Remove ${comp.name}? What you watch about them and the changes found go too.`}
                          confirmLabel="Yes, remove"
                          pendingLabel="Removing…"
                        />
                      </div>
                    </Disclosure>
                  ) : null}
                </Card>
              );
            })}
          </div>
        )}
      </section>

      {canWrite ? (
      <section aria-label="Add a competitor" className="mb-8">
        <h2 className="mb-2 font-medium">Add a competitor</h2>
        <Card>
          <ActionForm
            action={addCompetitor.bind(null, org, brand)}
            submitLabel="Add competitor"
            resetOnSuccess
          >
            {/* The fields have a grid of their own: a refusal the form shows stays above them,
                not in a grid cell that pushes the fields around. */}
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="competitor-name" label="Name">
                <Input id="competitor-name" name="name" required maxLength={200} />
              </Field>
              <Field id="competitor-domains" label="Websites (comma separated)">
                <Input id="competitor-domains" name="domains" placeholder="example.com" />
              </Field>
            </div>
          </ActionForm>
        </Card>
      </section>

      ) : null}

      {canWrite && competitors.length > 0 ? (
        <section aria-label="Watch something new">
          <h2 className="mb-2 font-medium">Watch something new</h2>
          <Card>
            <ActionForm
              action={addWatch.bind(null, org, brand)}
              submitLabel="Start watching"
              resetOnSuccess
              className="flex flex-col gap-3"
            >
              <WatchTarget competitors={competitors.map((c) => ({ id: c.id, name: c.name, domains: c.domains }))} />
              <Disclosure label="More options" openLabel="Fewer options" keepMounted>
                <div className="flex flex-col gap-3 pt-2">
                  <Field id="label" label="Name it (optional)">
                    <Input id="label" name="label" placeholder="e.g. Their offers page" />
                  </Field>
                  <label className="flex items-center gap-2 text-[0.8125rem]">
                    <input type="checkbox" name="demo" /> Use test data (nothing is read from the
                    internet)
                  </label>
                </div>
              </Disclosure>
            </ActionForm>
          </Card>
        </section>
      ) : null}
    </>
  );
}
