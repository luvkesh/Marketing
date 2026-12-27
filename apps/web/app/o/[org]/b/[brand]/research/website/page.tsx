import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { CAPTURE_STATUS, captureReason, day } from "@/lib/research";
import {
  CONFIDENCE_LABEL,
  DRAFT_STATUS,
  MAX_PAGES,
  pagesLine,
  type ProfileDraft,
  PROFILER,
  READ_STATUS,
  readReason,
  readsWithPages,
  sectionLabel,
  working,
} from "@/lib/website";
import { can, rightsIn } from "@/lib/roles";

import { askForProposals, readWebsite } from "./actions";

export default async function Website({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const timeZone = await brandTimeZone(org, brand);
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/research/website`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [me, reads, drafts, profiler] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads", { params: { path, query: { limit: 10 } } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/profile-drafts", { params: { path, query: { limit: 10 } } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}", {
        params: { path: { ...path, agent_id: PROFILER }, query: { days: 1, limit: 1 } },
      })
      .then((r) => data(r, returnTo)),
  ]);
  const rights = rightsIn(me, org);
  const latest = reads[0];
  const detail = latest
    ? data(
        await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads/{site_read_id}", {
          params: { path: { ...path, site_read_id: latest.id } },
        }),
        returnTo,
      )
    : null;
  const usable = readsWithPages(reads);
  const drafting = drafts.some((d) => d.status === "requested" || d.status === "drafting");

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/research`} className="text-accent hover:underline">
          Back to research
        </Link>
      </p>
      <PageHeader
        title="Our website"
        description="Read your own website into research, then let the AI propose brand guidelines from it. Only pages your site's reading rules (robots.txt) allow are read, and nothing changes until a person confirms."
      />
      {working(reads, drafts) ? <PollRefresh seconds={5} /> : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-w-0 flex-col gap-6">
          <section aria-labelledby="proposals" className="flex flex-col gap-3">
            <h2 id="proposals" className="font-medium">
              Guideline proposals
            </h2>
            {drafts.length === 0 ? (
              <EmptyState title="No proposals yet">
                Once the website has been read, ask the AI brand profiler for proposals. They appear here and on the Brand guidelines page.
              </EmptyState>
            ) : (
              drafts.map((d) => <DraftCard key={d.id} d={d} guidelines={`${base}/guidelines`} timeZone={timeZone} />)
            )}
          </section>

          <section aria-labelledby="reads" className="flex flex-col gap-3">
            <h2 id="reads" className="font-medium">
              Reads of the website
            </h2>
            {reads.length === 0 ? (
              <EmptyState title="The website has not been read yet">
                {can(rights, "brand.site_read")
                  ? "Confirm the brand’s domain, and its pages become research sources."
                  : "Your Super Admin confirms the brand’s domain, and its pages become research sources."}
              </EmptyState>
            ) : (
              <ul aria-label="Reads of the website" className="flex flex-col gap-2">
                {reads.map((r) => (
                  <li key={r.id}>
                    <Card className="flex flex-col gap-1 text-[0.8125rem]">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">{r.domain}</span>
                        <Badge tone={READ_STATUS[r.status].tone}>{READ_STATUS[r.status].label}</Badge>
                        <span className="text-fg-muted">{day(r.created_at, timeZone)}</span>
                      </span>
                      <span>{pagesLine(r.pages)}</span>
                      {r.status === "failed" ? <span className="text-danger">{readReason(r)}</span> : null}
                      {r.sitemaps.length > 0 ? (
                        <span className="text-fg-muted">
                          Sitemaps: {r.sitemaps.join(", ")}
                          {r.pages_listed !== null ? ` (${r.pages_listed} pages listed)` : ""}
                        </span>
                      ) : r.status === "read" ? (
                        <span className="text-fg-muted">No list of pages (sitemap), so only the home page was read.</span>
                      ) : null}
                    </Card>
                  </li>
                ))}
              </ul>
            )}
            {detail && detail.captures.length > 0 ? (
              <Card className="overflow-x-auto p-0">
                <table className="w-full text-[0.8125rem]">
                  <caption className="px-4 pt-3 text-left font-medium">Pages of the latest read</caption>
                  <thead className="text-left text-fg-muted">
                    <tr>
                      <th className="px-4 py-2 font-medium">Page</th>
                      <th className="px-4 py-2 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.captures.map((c) => (
                      <tr key={c.id} className="border-t border-border">
                        <td className="break-all px-4 py-2">{c.url}</td>
                        <td className="px-4 py-2">
                          <span className="flex flex-wrap items-center gap-2">
                            <Badge tone={CAPTURE_STATUS[c.status].tone}>{CAPTURE_STATUS[c.status].label}</Badge>
                            {c.status === "refused" || c.status === "failed" ? (
                              <span className="text-fg-muted">{captureReason(c.reason, c.detail)}</span>
                            ) : null}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            ) : null}
          </section>
        </div>

        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="read">
            <h2 id="read" className="mb-3 font-medium">
              Read our website
            </h2>
            {can(rights, "brand.site_read") ? (
              <ActionForm action={readWebsite.bind(null, org, brand)} submitLabel="Read the website">
                <Field id="domain" label="Website" hint="The brand's own domain, such as example.com.">
                  <Input id="domain" name="domain" minLength={3} maxLength={300} required />
                </Field>
                <Field id="max_pages" label="Most pages" hint={`The home page first, then the shallowest pages; at most ${MAX_PAGES}.`}>
                  <Input id="max_pages" name="max_pages" type="number" min={1} max={MAX_PAGES} defaultValue={MAX_PAGES} required />
                </Field>
                <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" name="confirm" className="mt-1" required />
                  <span>This is the brand&rsquo;s own website, and it may be read.</span>
                </label>
              </ActionForm>
            ) : (
              <p className="text-[0.8125rem]">Only your Super Admin can have the website read.</p>
            )}
          </Card>

          <Card role="region" aria-labelledby="ask">
            <h2 id="ask" className="mb-3 font-medium">
              Ask for guideline proposals
            </h2>
            {!can(rights, "guidelines.write") ? (
              <p className="text-[0.8125rem]">Your role cannot ask for guideline proposals.</p>
            ) : profiler.current_version === null ? (
              <InlineAlert title="The AI brand profiler is not active yet">
                It needs a passing evaluation on a real model before it can propose guidelines. Until then, write them on the
                Guidelines page.{" "}
                <Link href={`${base}/workforce/${PROFILER}`} className="text-accent hover:underline">
                  See the AI brand profiler
                </Link>
              </InlineAlert>
            ) : usable.length === 0 ? (
              <p className="text-[0.8125rem]">Read the website first. Proposals need at least one page that was read.</p>
            ) : drafting ? (
              <p className="text-[0.8125rem]">The AI brand profiler is drafting proposals. This page refreshes until they arrive.</p>
            ) : (
              <ActionForm action={askForProposals.bind(null, org, brand)} submitLabel="Ask for proposals">
                <Field id="site_read_id" label="Read" hint="The AI reads that read's pages.">
                  <Select id="site_read_id" name="site_read_id" defaultValue={usable[0]!.id}>
                    {usable.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.domain}, {day(r.created_at, timeZone)} ({pagesLine(r.pages)})
                      </option>
                    ))}
                  </Select>
                </Field>
              </ActionForm>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}

function DraftCard({ d, guidelines, timeZone }: { d: ProfileDraft; guidelines: string; timeZone: string }) {
  const status = DRAFT_STATUS[d.status];
  return (
    <Card role="article" aria-label={`Proposals of ${day(d.created_at, timeZone)}`} className="flex flex-col gap-3 text-[0.8125rem]">
      <span className="flex flex-wrap items-center gap-2">
        <Badge tone={status.tone}>{status.label}</Badge>
        {d.confidence ? <Badge tone="neutral">{CONFIDENCE_LABEL[d.confidence]}</Badge> : null}
        <span className="text-fg-muted">{day(d.created_at, timeZone)}</span>
      </span>
      {d.status === "failed" ? <p className="text-danger">{d.reason ?? "The AI brand profiler could not answer."}</p> : null}
      {d.summary ? <p>{d.summary}</p> : null}
      {d.proposals.length > 0 ? (
        <>
          <ul aria-label="Proposed sections" className="flex flex-col gap-3">
            {d.proposals.map((p) => (
              <li key={p.guideline_id} className="flex flex-col gap-1 border-t border-border pt-3">
                <span className="font-medium">{sectionLabel(p.section)}</span>
                <p className="whitespace-pre-wrap">{p.text}</p>
                <p className="text-fg-muted">Why: {p.rationale}</p>
                {p.warnings.map((w) => (
                  <span key={w} className="flex">
                    <Badge tone="warning">{w}</Badge>
                  </span>
                ))}
                <ul aria-label={`Pages for ${sectionLabel(p.section)}`} className="flex flex-col gap-1 text-fg-muted">
                  {p.citations.map((c) => (
                    <li key={c.source_id}>
                      &ldquo;{c.quote}&rdquo; ({c.title ?? c.url ?? "a page of the site"})
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
          <Link href={guidelines} className="text-accent hover:underline">
            Confirm or reject them on the Brand guidelines page
          </Link>
        </>
      ) : null}
      {d.gaps.length > 0 ? (
        <div>
          <p className="font-medium">What the site does not show</p>
          <ul className="list-disc pl-5">
            {d.gaps.map((g) => (
              <li key={g}>{g}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </Card>
  );
}
