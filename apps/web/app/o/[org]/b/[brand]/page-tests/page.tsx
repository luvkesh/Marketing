import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { ConfirmAction } from "@/components/confirm-action";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { conclusionText, nextVariantName, points, testStatus, variantChangeLabel, variantClosed, variantSlug } from "@/lib/page-tests";
import { inZone } from "@/lib/publishing";
import { can, rightsIn } from "@/lib/roles";

import { addVariant, createPageTest, endPageTest, startPageTest } from "./actions";
import { count } from "@/lib/numbers";

type PageTest = components["schemas"]["PageTestOut"];
type Metric = components["schemas"]["ResultsOut"]["pages"][number]["rate"];
type MetricLike = Pick<Metric, "value" | "status" | "unit" | "currency" | "classification" | "reason" | "data_realm">;
interface Results {
  conclusion: string;
  reason: string | null;
  winner_variant_id: string | null;
  required_sessions: number | null;
  pages: {
    variant_id: string | null;
    name: string;
    difference: number | null;
    sessions: MetricLike;
    key_events: MetricLike;
    rate: MetricLike;
  }[];
}


/** Landing page tests (growth backlog EG.3): a live page of the site against new versions,
 * judged in code from the sessions and key events Google Analytics reads per page. */
export default async function PageTests({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/page-tests`);
  const path = { org_id: org, brand_id: brand };
  const [brandRow, me, tests, sites] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/page-tests", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites", { params: { path } }).then(data),
  ]);
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "creative.write");
  const zone = brandRow.timezone;
  const cmsSites = sites.filter((s) => s.mode === "cms" && s.status === "active");
  const pages = canWrite
    ? await Promise.all(
        cmsSites.map(async (s) => {
          const read = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/pages", {
            params: { path: { ...path, site_id: s.id } },
          });
          return { site: s, pages: (read.data ?? []).filter((p) => p.status === "live" && !p.protected) };
        }),
      )
    : [];
  const results = new Map<string, Results>();
  await Promise.all(
    tests
      .filter((t) => t.status !== "draft")
      .map(async (t) => {
        const read = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/page-tests/{test_id}/results", {
          params: { path: { ...path, test_id: t.id } },
        });
        if (read.data) results.set(t.id, read.data);
      }),
  );
  return (
    <>
      <PageHeader
        title="Page tests"
        description="Pit a new version of a page against the one you have, and see which brings more enquiries or bookings."
      />
      <Disclosure label="How a page test works" openLabel="Hide how a page test works" className="mb-4">
        <ol className="flex max-w-2xl list-decimal flex-col gap-1 pl-5 text-[0.8125rem] text-fg-muted">
          <li>Choose a live page and say what you expect to change.</li>
          <li>Add one to three new versions. Each is a new page drafted from the original, checked and approved on the Website page, then published.</li>
          <li>
            In your website&apos;s settings (an SEO plugin, for example), set each new page&apos;s canonical address to the
            original page. Search engines then treat them as one page; the test will not start without it.
          </li>
          <li>Send visitors to each version, for example with one ad per version. The app never redirects anyone.</li>
          <li>
            Google Analytics counts sessions and key events per page. The app works out the result; a person who did not
            make the test can copy the winner onto the original. The test pages are then taken down.
          </li>
        </ol>
      </Disclosure>
      {canWrite ? <NewTest org={org} brand={brand} pages={pages} /> : null}
      {tests.length === 0 ? (
        <Card>
          <EmptyState title="No page tests yet">
            {canWrite && pages.some((s) => s.pages.length > 0)
              ? "Make one above to try a new version of a page."
              : canWrite
                ? "Connect your website first; then you can try a new version of one of its pages here."
                : "A test appears here once your Super Admin, an admin or a marketer makes one."}
          </EmptyState>
        </Card>
      ) : (
        <ul className="flex flex-col gap-3" data-testid="page-tests">
          {tests.map((t) => (
            <TestItem
              key={t.id}
              t={t}
              org={org}
              brand={brand}
              base={base}
              zone={zone}
              results={results.get(t.id)}
              canWrite={canWrite}
              canEnd={can(rights, "actions.execute")}
              isCreator={me.id === t.created_by}
              takenPaths={tests.flatMap((x) => x.variants.filter((v) => !variantClosed(v.change_status)).map((v) => v.path))}
            />
          ))}
        </ul>
      )}
    </>
  );
}

function NewTest({
  org,
  brand,
  pages,
}: {
  org: string;
  brand: string;
  pages: { site: { id: string; name: string }; pages: { ref: string; path: string; title: string }[] }[];
}) {
  const choices = pages.flatMap((s) => s.pages.map((p) => ({ value: `${s.site.id}|${p.ref}`, label: `${s.site.name}: ${p.title || p.path} (${p.path})` })));
  if (choices.length === 0) {
    return (
      <Card className="mb-4 text-[0.8125rem] text-fg-muted">
        Page tests need a website connected through its CMS (WordPress, Shopify or Webflow) on the Website page.
      </Card>
    );
  }
  return (
    <Card className="mb-4">
      <h2 className="mb-2 font-medium">Test a page</h2>
      <ActionForm action={createPageTest.bind(null, org, brand)} submitLabel="Make the test" resetOnSuccess className="flex flex-col gap-3">
        <Field id="pt-page" label="Page">
          <Select id="pt-page" name="page" required>
            {choices.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="pt-name" label="Name">
          <Input id="pt-name" name="name" maxLength={200} required />
        </Field>
        <Field id="pt-hypothesis" label="What you expect" hint="For example: a headline that names the offer gets more enquiries.">
          <Textarea id="pt-hypothesis" name="hypothesis" rows={2} maxLength={4000} required />
        </Field>
        <div className="flex flex-wrap gap-3">
          <Field id="pt-baseline" label="Enquiries per 100 visits now" hint="Your best guess; Results shows it per page.">
            <Input id="pt-baseline" name="baseline" inputMode="decimal" defaultValue="3" required />
          </Field>
          <Field id="pt-effect" label="Smallest change worth finding (points)" hint="Smaller changes need more visits.">
            <Input id="pt-effect" name="effect" inputMode="decimal" defaultValue="1" required />
          </Field>
        </div>
        <Disclosure keepMounted label="More options" openLabel="Fewer options">
          <div className="flex flex-wrap gap-3 pt-2">
            <Field id="pt-days" label="Longest run (days)">
              <Input id="pt-days" name="max_days" type="number" min={7} max={90} defaultValue={28} />
            </Field>
            <Field id="pt-alpha" label="Chance of a false winner" hint="0.05 is 5 in 100.">
              <Input id="pt-alpha" name="alpha" inputMode="decimal" defaultValue="0.05" />
            </Field>
            <Field id="pt-power" label="Chance to find a real change" hint="0.8 is 80 in 100.">
              <Input id="pt-power" name="power" inputMode="decimal" defaultValue="0.8" />
            </Field>
          </div>
        </Disclosure>
      </ActionForm>
    </Card>
  );
}

function Value({ m }: { m: MetricLike }) {
  return (
    <MetricValue
      value={m.value}
      status={m.status}
      unit={m.unit}
      currency={m.currency ?? null}
      classification={m.classification}
      reason={m.reason}
      realm={m.data_realm}
    />
  );
}

function TestItem({
  t,
  org,
  brand,
  base,
  zone,
  results,
  canWrite,
  canEnd,
  isCreator,
  takenPaths,
}: {
  t: PageTest;
  org: string;
  brand: string;
  base: string;
  zone: string;
  results: Results | undefined;
  canWrite: boolean;
  canEnd: boolean;
  isCreator: boolean;
  /** Every open version's address, in every test: the default address avoids them. */
  takenPaths: readonly string[];
}) {
  const status = testStatus(t.status);
  // A version whose page draft was replaced or rejected is added again under its own name.
  const active = t.variants.filter((v) => !variantClosed(v.change_status));
  const nextName = nextVariantName(active.map((v) => v.name));
  const winner = results?.conclusion === "variant_better" ? t.variants.find((v) => v.id === results.winner_variant_id) : undefined;
  return (
    <li>
      <Card className="flex flex-col gap-3" data-testid="page-test">
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="font-medium">{t.name}</span>
          <a
            className="inline-flex min-h-11 min-w-11 items-center wrap-anywhere text-accent hover:underline sm:min-h-0 sm:min-w-0"
            href={t.original_url}
            target="_blank"
            rel="noreferrer"
          >
            {t.original_path === "/" ? "Home page (/)" : t.original_path}
          </a>
          {t.started_at ? <span className="text-fg-muted">started {inZone(t.started_at, zone)}</span> : null}
          {t.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        <p className="text-[0.8125rem] text-fg-muted">{t.hypothesis}</p>
        {t.variants.length ? (
          <ul className="flex flex-col gap-1 text-[0.8125rem]" aria-label="New versions">
            {t.variants.map((v) => (
              <li key={v.id} className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{v.name}</span>
                <Link className="text-accent hover:underline" href={`${base}/website/${t.site_id}/changes/${v.site_change_id}`}>
                  {v.path}
                </Link>
                <span className="text-fg-muted">{variantChangeLabel(v.change_status)}</span>
                {v.removal_change_id ? <span className="text-fg-muted">taken down after the test</span> : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[0.8125rem] text-fg-muted">No new versions yet.</p>
        )}
        {results ? (
          <div className="flex flex-col gap-2 border-t border-border pt-2 text-[0.8125rem]" data-testid="page-test-results">
            <p>
              <span className="font-medium">{conclusionText(results.conclusion)}</span>{" "}
              {results.reason ? <span className="text-fg-muted">{results.reason}</span> : null}
              {winner ? <span> {winner.name} brought more enquiries per visit.</span> : null}
            </p>
            {results.pages.length ? (
              <ul className="flex flex-col gap-1">
                {results.pages.map((p) => (
                  <li key={p.variant_id ?? "original"} className="flex flex-wrap items-baseline gap-3">
                    <span className="font-medium">{p.name}</span>
                    <span>
                      Visits: <Value m={p.sessions} />
                    </span>
                    <span>
                      Enquiries: <Value m={p.key_events} />
                    </span>
                    <span>
                      Per 100 visits: <Value m={p.rate} />
                    </span>
                    {points(p.difference) ? <span className="text-fg-muted">{points(p.difference)}</span> : null}
                  </li>
                ))}
              </ul>
            ) : null}
            {results.required_sessions ? (
              <p className="text-fg-muted">Each page needs {count(results.required_sessions)} visits for a fair answer.</p>
            ) : null}
          </div>
        ) : null}
        {t.status === "draft" && canWrite ? (
          <div className="flex flex-col gap-3 border-t border-border pt-2">
            {active.length < 3 ? (
              <Disclosure label="Add a new version" openLabel="Hide the new version form">
                <ActionForm
                  action={addVariant.bind(null, org, brand, t.id)}
                  submitLabel="Draft the new version"
                  resetOnSuccess
                  className="flex flex-col gap-3 pt-2"
                >
                  <Field id={`v-name-${t.id}`} label="Name" hint="For example B.">
                    <Input id={`v-name-${t.id}`} name="name" maxLength={80} defaultValue={nextName} required />
                  </Field>
                  <Field id={`v-slug-${t.id}`} label="Address of the new page" hint="Lower-case letters, digits and dashes.">
                    <Input
                      id={`v-slug-${t.id}`}
                      name="slug"
                      maxLength={100}
                      defaultValue={variantSlug(nextName, t.original_path, takenPaths)}
                      pattern="[a-z0-9]+(-[a-z0-9]+)*"
                      required
                    />
                  </Field>
                  <Field id={`v-title-${t.id}`} label="New title (optional)">
                    <Input id={`v-title-${t.id}`} name="title" maxLength={300} />
                  </Field>
                  <Field id={`v-body-${t.id}`} label="New page text (optional)" hint="Left empty, the original's text is used; edit it on the Website page.">
                    <Textarea id={`v-body-${t.id}`} name="body" rows={3} />
                  </Field>
                </ActionForm>
              </Disclosure>
            ) : null}
            {t.variants.length ? (
              <ActionForm action={startPageTest.bind(null, org, brand, t.id)} submitLabel="Start the test" />
            ) : null}
          </div>
        ) : null}
        {t.status === "running" && canEnd ? (
          <div className="flex flex-wrap items-center gap-2 border-t border-border pt-2">
            {winner && !isCreator ? (
              <ActionForm action={endPageTest.bind(null, org, brand, t.id, winner.id)} submitLabel={`Use ${winner.name} on the original page`} />
            ) : null}
            {winner && isCreator ? (
              <span className="text-[0.8125rem] text-fg-muted">Someone who did not make this test copies the winner.</span>
            ) : null}
            <ConfirmAction
              action={endPageTest.bind(null, org, brand, t.id, null)}
              label="End without changing the page"
              question="This ends the test for good and takes every new version's page off the site. The original page stays as it is."
              confirmLabel="Yes, end the test"
              pendingLabel="Ending…"
            />
          </div>
        ) : null}
        {t.status === "ended" && t.winner_change_id ? (
          <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/website/${t.site_id}/changes/${t.winner_change_id}`}>
            The winner&apos;s text on the original page, waiting for review
          </Link>
        ) : null}
      </Card>
    </li>
  );
}
