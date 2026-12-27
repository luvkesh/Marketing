import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { can, rightsIn } from "@/lib/roles";
import { teamOf } from "@/lib/team-names";
import { todayIn } from "@/lib/when";
import {
  bestAllowed,
  byTopic,
  CAPTURE_STATUS,
  captureReason,
  day,
  GRADE_MEANING,
  GRADE_SHORT,
  GRADE_TONE,
  GRADES,
  KIND_LABEL,
  percent,
  recordedBy,
  snapshotHref,
  type Source,
  sourceHref,
} from "@/lib/research";

import { addDocument, addReference, archiveFinding, capturePage, recordFinding } from "./actions";

const LIMIT = 200;
const RECENT_CAPTURES = 10;
// Documents the API lets research cite (mos.knowledge VERIFIED_STATUSES).
const VERIFIED = ["stored", "processing", "ready", "unparseable"];

function RealmBadge({ realm }: { realm: string }) {
  if (realm === "live") return null;
  return <Badge tone="warning">{realm === "demo" ? "Demo data" : "Test data"}</Badge>;
}

export default async function Research({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const timeZone = await brandTimeZone(org, brand);
  const query = await searchParams;
  const status = query.status === "archived" ? "archived" : "active";
  const base = `/o/${org}/b/${brand}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(`${base}/research`);
  const [findings, sources, documents, captures, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/findings", {
        params: { path, query: { status, limit: LIMIT } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources", { params: { path, query: { limit: LIMIT } } })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/captures", {
        params: { path, query: { limit: RECENT_CAPTURES } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  // Recording findings and adding sources is for the roles that write knowledge.
  const canWrite = can(rightsIn(me, org), "knowledge.write");
  // Names for "Recorded … by": read only when a person recorded one that is not the caller's.
  const team = findings.some((f) => f.created_by_type === "user" && f.created_by_id && f.created_by_id !== me.id)
    ? await teamOf(client, org, brand, me.id)
    : { names: {} };
  const sourceById = new Map(sources.map((s) => [s.id, s]));
  const reading = captures.some((c) => c.status === "requested");
  const cited = sources.find((s) => s.id === query.cite);
  // A source just cited from Analytics comes first, ticked.
  const choices = cited ? [cited, ...sources.filter((s) => s !== cited)] : sources;
  // No source supports a grade stronger than this one: stronger grades are offered off.
  const strongest = bestAllowed(sources);
  const verified = documents.filter((d) => VERIFIED.includes(d.status));
  const topics = [...new Set(findings.map((f) => f.topic))].sort();
  const today = todayIn(timeZone);

  return (
    <>
      {reading ? <PollRefresh seconds={3} /> : null}
      <PageHeader
        title="Research"
        description="What you know about your market, competitors and customers, with the sources behind each finding. Demo data is badged and never counts as real evidence."
      />
      <div className={canWrite ? "grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]" : "grid gap-6"}>
        <div className="flex flex-col gap-6">
          <div className="flex flex-wrap items-center gap-3">
            <nav aria-label="Finding status" className="mos-segmented">
              {(["active", "archived"] as const).map((s) => (
                <Link
                  key={s}
                  href={s === "active" ? `${base}/research` : `${base}/research?status=archived`}
                  aria-current={s === status ? "page" : undefined}
                >
                  {s === "active" ? "Active findings" : "Archived"}
                </Link>
              ))}
            </nav>
            <Link href={`${base}/research/website`} className="ml-auto text-sm text-accent hover:underline">
              Our website
            </Link>
            <Link href={`${base}/research/search-queries`} className="text-sm text-accent hover:underline">
              Search queries
            </Link>
            <Link href={`${base}/research/questions`} className="text-sm text-accent hover:underline">
              Ask the AI researcher
            </Link>
          </div>
          {findings.length === 0 ? (
            <Card>
              <EmptyState title={status === "active" ? "No findings yet" : "Nothing archived"}>
                {status === "active"
                  ? "Add a source, then record what it shows. Every finding cites at least one source."
                  : "Findings that are no longer valid are kept here with the reason."}
              </EmptyState>
            </Card>
          ) : null}
          {findings.length === LIMIT ? (
            <p className="text-[0.8125rem] text-fg-muted">Showing the newest {LIMIT} findings.</p>
          ) : null}
          {byTopic(findings).map(([topic, items]) => (
            <section key={topic} aria-label={`Topic: ${topic}`} className="flex flex-col gap-3">
              <h2 className="font-medium">{topic}</h2>
              {items.map((f) => (
                <Card key={f.id} role="article" aria-label={f.summary} className="flex flex-col gap-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <p className="max-w-prose whitespace-pre-line">{f.summary}</p>
                    <div className="flex flex-wrap gap-1.5">
                      <Badge tone={GRADE_TONE[f.evidence_grade]}>Grade {f.evidence_grade}</Badge>
                      <Badge>Relevance {percent(f.relevance)}</Badge>
                      <RealmBadge realm={f.data_realm} />
                    </div>
                  </div>
                  <p className="text-[0.75rem] text-fg-muted">
                    Recorded {day(f.created_at, timeZone)} by {recordedBy(f, me.id, team.names)}
                    {f.proposed_by_execution_id ? ", proposed by the AI researcher" : ""}
                  </p>
                  <div>
                    <h3 className="text-[0.8125rem] font-medium">Sources</h3>
                    <ol className="mt-1 flex list-decimal flex-col gap-1 pl-5 text-[0.8125rem]">
                      {f.sources.map((c) => (
                        <li key={c.source.id}>
                          <SourceTitle source={c.source} base={base} />
                          <SnapshotLink source={c.source} base={base} />
                          <span className="text-fg-muted">
                            {" "}
                            · {KIND_LABEL[c.source.kind] ?? c.source.kind}
                            {c.source.publisher ? ` · ${c.source.publisher}` : ""} · retrieved {day(c.source.retrieved_at, timeZone)}
                            {c.locator ? ` · ${c.locator}` : ""}
                          </span>{" "}
                          <RealmBadge realm={c.source.data_realm} />
                          {c.quote ? (
                            <blockquote className="mt-1 border-l-2 border-border pl-2 text-fg-muted">{c.quote}</blockquote>
                          ) : null}
                        </li>
                      ))}
                    </ol>
                  </div>
                  {f.status === "active" && !canWrite ? null : f.status === "active" ? (
                    <Disclosure label="Archive…" openLabel="Keep it">
                      <div className="mt-3">
                        <ActionForm
                          action={archiveFinding.bind(null, org, brand, f.id)}
                          submitLabel="Archive finding"
                          variant="secondary"
                        >
                          <Field id={`reason-${f.id}`} label="Why it no longer holds">
                            <Input id={`reason-${f.id}`} name="reason" required minLength={3} maxLength={500} />
                          </Field>
                        </ActionForm>
                      </div>
                    </Disclosure>
                  ) : (
                    <p className="text-[0.8125rem] text-fg-muted">
                      Archived {f.archived_at ? day(f.archived_at, timeZone) : ""}: {f.archive_reason}
                    </p>
                  )}
                </Card>
              ))}
            </section>
          ))}

          <Card role="region" aria-labelledby="sources-heading" className="overflow-x-auto p-0">
            <h2 id="sources-heading" className="px-4 pt-4 font-medium">
              Sources
            </h2>
            {sources.length === 0 ? (
              <div className="p-4">
                <EmptyState title="No sources yet">
                  Capture a web page, add a reference, cite a knowledge document, or cite a number from Results.
                </EmptyState>
              </div>
            ) : (
              <table className="mt-2 w-full text-sm">
                <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">Source</th>
                    <th className="hidden px-4 py-2 font-medium sm:table-cell">Kind</th>
                    <th className="hidden px-4 py-2 font-medium sm:table-cell">Supports</th>
                    <th className="hidden px-4 py-2 font-medium sm:table-cell">Retrieved</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {sources.map((s) => (
                    <tr key={s.id}>
                      <td className="px-4 py-2 wrap-anywhere">
                        <SourceTitle source={s} base={base} />
                        <SnapshotLink source={s} base={base} /> <RealmBadge realm={s.data_realm} />
                        {s.publisher ? <p className="text-[0.75rem] text-fg-muted">{s.publisher}</p> : null}
                        {s.excerpt ? <p className="text-[0.75rem] text-fg-muted">{s.excerpt}</p> : null}
                        {/* On phones the other columns go here, so the title has room. */}
                        <p className="text-[0.75rem] text-fg-muted sm:hidden">
                          {KIND_LABEL[s.kind] ?? s.kind} · up to grade {s.max_grade} · retrieved {day(s.retrieved_at, timeZone)}
                        </p>
                      </td>
                      <td className="hidden px-4 py-2 text-fg-muted sm:table-cell">{KIND_LABEL[s.kind] ?? s.kind}</td>
                      <td className="hidden px-4 py-2 sm:table-cell">up to grade {s.max_grade}</td>
                      <td className="hidden px-4 py-2 whitespace-nowrap text-fg-muted sm:table-cell">{day(s.retrieved_at, timeZone)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>

        {canWrite ? (
        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="record-finding" className="scroll-mt-4">
            <h2 id="record-finding" className="mb-4 font-medium">
              Record a finding
            </h2>
            {sources.length === 0 ? (
              <EmptyState title="Add a source first">A finding cannot be saved without at least one source.</EmptyState>
            ) : (
              <ActionForm action={recordFinding.bind(null, org, brand)} submitLabel="Record finding" resetOnSuccess>
                <Field id="topic" label="Topic" hint="For example: competitor pricing, monsoon travel demand.">
                  <Input id="topic" name="topic" required maxLength={200} list="research-topics" />
                </Field>
                <datalist id="research-topics">
                  {topics.map((t) => (
                    <option key={t} value={t} />
                  ))}
                </datalist>
                <Field id="summary" label="Finding">
                  <Textarea id="summary" name="summary" required maxLength={5000} />
                </Field>
                <Field id="evidence_grade" label="How strong the evidence is" hint="No stronger than the best source you pick.">
                  <Select id="evidence_grade" name="evidence_grade" defaultValue={cited ? (bestAllowed([cited]) ?? "C") : strongest && GRADES.indexOf(strongest) > GRADES.indexOf("C") ? strongest : "C"}>
                    {GRADES.map((g) => {
                      const tooStrong = strongest !== null && GRADES.indexOf(g) < GRADES.indexOf(strongest);
                      return (
                        <option key={g} value={g} disabled={tooStrong}>
                          {g}: {GRADE_SHORT[g]}
                          {tooStrong ? " (no source supports it)" : ""}
                        </option>
                      );
                    })}
                  </Select>
                </Field>
                <Disclosure label="What the grades mean" openLabel="Hide what the grades mean">
                  <dl className="mt-2 grid grid-cols-[1.5rem_1fr] gap-x-2 gap-y-1 text-[0.8125rem] text-fg-muted">
                    {GRADES.map((g) => (
                      <div key={g} className="contents">
                        <dt className="font-medium text-fg">{g}</dt>
                        <dd>{GRADE_MEANING[g]}</dd>
                      </div>
                    ))}
                  </dl>
                </Disclosure>
                <Field id="relevance" label="How much it matters (%)" hint="How much this matters to your goals, 0 to 100.">
                  <Input id="relevance" name="relevance" type="number" min={0} max={100} step={1} required defaultValue={50} />
                </Field>
                <fieldset className="flex flex-col gap-2">
                  <legend className="mb-1 text-[0.8125rem] font-medium">Sources</legend>
                  <p className="text-[0.8125rem] text-fg-muted">Tick each source this finding rests on. At least one.</p>
                  <div className="flex max-h-96 flex-col divide-y divide-border overflow-y-auto">
                    {choices.map((s) => (
                      <SourceChoice key={s.id} source={s} checked={s.id === cited?.id} timeZone={timeZone} />
                    ))}
                  </div>
                </fieldset>
              </ActionForm>
            )}
          </Card>

          <Card role="region" aria-labelledby="capture-page">
            <h2 id="capture-page" className="mb-1 font-medium">
              Capture a web page
            </h2>
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              A public page is read once, if the site&apos;s <GlossaryTerm id="robots_txt">reading rules</GlossaryTerm> allow it, and
              kept as it was read, up to 2 MB. Evidence from it is grade C at best.
            </p>
            <ActionForm action={capturePage.bind(null, org, brand)} submitLabel="Capture page" resetOnSuccess>
              <Field id="capture-url" label="Page address">
                <Input id="capture-url" name="url" type="url" required maxLength={2000} placeholder="https://" />
              </Field>
            </ActionForm>
            {captures.length ? (
              <ul aria-label="Recent captures" className="mt-4 flex flex-col divide-y divide-border text-[0.8125rem]">
                {captures.map((c) => {
                  const status = CAPTURE_STATUS[c.status];
                  const source = c.source_id ? sourceById.get(c.source_id) : undefined;
                  return (
                    <li key={c.id} className="flex flex-col gap-0.5 py-2">
                      <div className="flex items-start justify-between gap-2">
                        <span className="break-all">{c.url}</span>
                        <Badge tone={status.tone}>{status.label}</Badge>
                      </div>
                      {c.status === "captured" ? (
                        <p className="text-fg-muted">
                          {source ? `Saved as "${source.title}"` : "Saved as a source"} · {day(c.finished_at ?? c.created_at, timeZone)}
                        </p>
                      ) : c.status === "requested" ? (
                        <p className="text-fg-muted">Asked {day(c.created_at, timeZone)}</p>
                      ) : (
                        <p className="text-fg-muted">{captureReason(c.reason, c.detail)}</p>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : null}
          </Card>

          <Card role="region" aria-labelledby="add-reference">
            <h2 id="add-reference" className="mb-1 font-medium">
              Add a reference
            </h2>
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              A report, article or published figure you read. Evidence from it is grade C at best.
            </p>
            <ActionForm action={addReference.bind(null, org, brand)} submitLabel="Add reference" resetOnSuccess>
              <Field id="ref-title" label="Title">
                <Input id="ref-title" name="title" required maxLength={300} />
              </Field>
              <Field id="ref-publisher" label="Publisher" hint="Give a publisher, a link, or both.">
                <Input id="ref-publisher" name="publisher" maxLength={200} />
              </Field>
              <Field id="ref-url" label="Link">
                <Input id="ref-url" name="url" type="url" maxLength={2000} placeholder="https://" />
              </Field>
              <Field id="ref-date" label="Date you read it">
                <Input id="ref-date" name="retrieved_on" type="date" required defaultValue={today} />
              </Field>
              <Field id="ref-excerpt" label="Quote (optional)">
                <Textarea id="ref-excerpt" name="excerpt" maxLength={4000} />
              </Field>
            </ActionForm>
          </Card>

          <Card role="region" aria-labelledby="cite-document">
            <h2 id="cite-document" className="mb-1 font-medium">
              Cite a knowledge document
            </h2>
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              One of the brand&apos;s own documents that passed its checks. Evidence from it is grade B at best.
            </p>
            {verified.length === 0 ? (
              <p className="text-[0.8125rem] text-fg-muted">
                No verified documents yet.{" "}
                <Link className="text-accent hover:underline" href={`${base}/knowledge`}>
                  Upload one on Knowledge
                </Link>
                .
              </p>
            ) : (
              <ActionForm action={addDocument.bind(null, org, brand)} submitLabel="Add document" resetOnSuccess>
                <Field id="doc-id" label="Document">
                  <Select id="doc-id" name="document_id" required defaultValue="">
                    <option value="" disabled>
                      Choose a document
                    </option>
                    {verified.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.title}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="doc-excerpt" label="Quote (optional)">
                  <Textarea id="doc-excerpt" name="excerpt" maxLength={4000} />
                </Field>
              </ActionForm>
            )}
          </Card>

          <Card role="region" aria-labelledby="cite-kpi">
            <h2 id="cite-kpi" className="mb-1 font-medium">
              Cite one of your numbers
            </h2>
            <p className="text-[0.8125rem] text-fg-muted">
              Check a number on{" "}
              <Link className="text-accent hover:underline" href={`${base}/analytics`}>
                Results
              </Link>
              , then choose Cite in research. Measured and calculated values support grade A; numbers a platform may still
              revise support grade B.
            </p>
          </Card>
        </div>
        ) : null}
      </div>
    </>
  );
}

function SourceTitle({ source, base }: { source: Source; base: string }) {
  const href = sourceHref(source, base);
  if (!href) return <span>{source.title}</span>;
  if (source.kind === "reference" || source.kind === "web_page") {
    return (
      <a className="text-accent hover:underline" href={href} target="_blank" rel="noopener noreferrer">
        {source.title}
      </a>
    );
  }
  return (
    <Link className="text-accent hover:underline" href={href} prefetch={false}>
      {source.title}
    </Link>
  );
}

function SnapshotLink({ source, base }: { source: Source; base: string }) {
  const href = snapshotHref(source, base);
  if (!href) return null;
  return (
    <>
      {" "}
      <a className="text-[0.75rem] text-accent hover:underline" href={href} aria-label={`Snapshot of ${source.title}`}>
        (snapshot)
      </a>
    </>
  );
}

function SourceChoice({ source, checked, timeZone }: { source: Source; checked: boolean; timeZone: string }) {
  const id = source.id;
  return (
    <div className="py-2">
      <label className="flex items-start gap-2 text-[0.8125rem]">
        <input type="checkbox" name="source" value={id} defaultChecked={checked} className="mt-0.5" />
        <span>
          {source.title}
          <span className="text-fg-muted">
            {" "}
            · {KIND_LABEL[source.kind] ?? source.kind} · up to grade {source.max_grade} · retrieved {day(source.retrieved_at, timeZone)}
          </span>{" "}
          <RealmBadge realm={source.data_realm} />
        </span>
      </label>
      <Disclosure keepMounted label="Page or quote" openLabel="Hide page and quote" className="mt-1 pl-6">
        <div className="mt-2 flex flex-col gap-2">
          <Input name={`locator-${id}`} aria-label={`Page or section in ${source.title}`} placeholder="Page or section" maxLength={200} />
          <Textarea name={`quote-${id}`} aria-label={`Quote from ${source.title}`} placeholder="Quote" maxLength={2000} className="min-h-16" />
        </div>
      </Disclosure>
    </div>
  );
}
