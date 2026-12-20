import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { brandTimeZone } from "@/lib/brand-time";
import { can, roleIn } from "@/lib/roles";
import { dateTime } from "@/lib/when";
import { api, data } from "@/lib/api";

import { addCompetitor, addWatch, checkNow, decideChange, setWatchStatus } from "./actions";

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
  const canWrite = can(roleIn(me, org), "knowledge.write");
  const fresh = changes.filter((c) => c.status === "new");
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
                    <span className="font-medium">{c.summary}</span>
                    {c.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
                  </div>
                  <p className="mt-1 text-[13px] text-fg-muted">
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
                  <h3 className="font-medium">{comp.name}</h3>
                  <p className="text-[13px] text-fg-muted">
                    {comp.domains.length ? comp.domains.join(", ") : "No website added"}
                  </p>
                  {mine.length === 0 ? (
                    <p className="mt-2 text-[13px] text-fg-muted">Nothing watched yet.</p>
                  ) : (
                    <ul className="mt-2 divide-y divide-border">
                      {mine.map((w) => (
                        <li
                          key={w.id}
                          className="flex flex-wrap items-center gap-3 py-2 text-[13px]"
                          data-testid="competitor-watch"
                        >
                          <Badge tone="info">{KIND_LABEL[w.kind] ?? w.kind}</Badge>
                          <span className="min-w-0 flex-1 truncate">{w.label ?? w.target}</span>
                          {w.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
                          {w.status === "paused" ? <Badge tone="neutral">paused</Badge> : null}
                          <span className="text-fg-muted">
                            {w.last_read_at
                              ? `Last checked ${dateTime(w.last_read_at, zone)}`
                              : w.kind === "ad_link"
                                ? "Saved"
                                : "Not read yet"}
                          </span>
                          {canWrite && w.kind !== "ad_link" && w.status === "active" ? (
                            <ActionForm
                              action={checkNow.bind(null, org, brand, w.id)}
                              submitLabel="Check now"
                              variant="secondary"
                              pendingLabel="Reading…"
                            />
                          ) : null}
                          {canWrite ? (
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
            className="grid gap-3 sm:grid-cols-2"
          >
            <Field id="competitor-name" label="Name">
              <Input id="competitor-name" name="name" required />
            </Field>
            <Field id="competitor-domains" label="Websites (comma separated)">
              <Input id="competitor-domains" name="domains" placeholder="example.com" />
            </Field>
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
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id="competitor_id" label="Competitor">
                  <Select id="competitor_id" name="competitor_id" defaultValue={competitors[0]!.id}>
                    {competitors.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="kind" label="What to watch">
                  <Select id="kind" name="kind" defaultValue="page">
                    <option value="page">A page on their website (prices, offers)</option>
                    <option value="instagram">Their Instagram account</option>
                    <option value="ad_link">An ad I found in an ad library</option>
                  </Select>
                </Field>
              </div>
              <Field id="target" label="Link or Instagram username">
                <Input id="target" name="target" placeholder="https://… or @username" required />
              </Field>
              <Disclosure label="More options" openLabel="Fewer options" keepMounted>
                <div className="flex flex-col gap-3 pt-2">
                  <Field id="label" label="Name it (optional)">
                    <Input id="label" name="label" placeholder="Goa fares page" />
                  </Field>
                  <label className="flex items-center gap-2 text-[13px]">
                    <input type="checkbox" name="demo" /> Use test data (nothing is read from the
                    internet)
                  </label>
                  <p className="text-[12px] text-fg-muted">
                    Meta&apos;s Ad Library shows most ads that ran only in India on its website,
                    not through its API, so paste the ad&apos;s link. Google&apos;s Ads
                    Transparency Center has no API either.
                  </p>
                </div>
              </Disclosure>
            </ActionForm>
          </Card>
        </section>
      ) : null}
    </>
  );
}
