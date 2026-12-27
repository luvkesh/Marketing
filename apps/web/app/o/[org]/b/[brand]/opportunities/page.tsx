import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { Lightbulb } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { ActionForm } from "@/components/action-form";
import { PageLinks } from "@/components/page-links";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { can, rightsIn } from "@/lib/roles";
import { GlossaryTerm } from "@/components/glossary-term";
import { WeightAllocator } from "@/components/weight-allocator";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { todayIn } from "@/lib/calendar";
import { goalEnded } from "@/lib/objectives";
import {
  effectiveWeights,
  type Factor,
  MOVES,
  type Opportunity,
  points,
  RATING_LABEL,
  RATINGS,
  reasonText,
  rulesVersion,
  share,
  STATUS,
  VIEW_LABEL,
  VIEWS,
  view,
} from "@/lib/opportunities";
import { GRADE_TONE } from "@/lib/research";

import { createOpportunity, editOpportunity, move, previewFactorWeights, rate, rescore, saveFactorWeights } from "./actions";

/** Ideas on one page (speed hunt 3: 100 of 300 were shown, silently, each with its edit forms). */
const IDEAS_PER_PAGE = 50;

function RealmBadge({ realm }: { realm: string }) {
  if (realm === "live") return null;
  return <Badge tone="warning">{realm === "demo" ? "Demo data" : "Test data"}</Badge>;
}

function RatingSelect({
  name,
  id,
  value,
  blocked,
}: {
  name: (typeof RATINGS)[number];
  id: string;
  value?: number | null;
  /** Why it cannot be rated here (fit needs a customer group); the select is then off. */
  blocked?: ReactNode;
}) {
  const { label, low, high } = RATING_LABEL[name];
  const off = Boolean(blocked) && !value;
  return (
    <div className="flex flex-col gap-1.5">
      <Field id={id} label={label} hint={off ? undefined : `1 (${low}) to 5 (${high})`}>
        <Select id={id} name={name} defaultValue={value ? String(value) : ""} disabled={off}>
          <option value="">Not assessed</option>
          {[1, 2, 3, 4, 5].map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </Select>
      </Field>
      {off ? <p className="text-[0.8125rem] text-fg-muted">{blocked}</p> : null}
    </div>
  );
}

function Breakdown({ factors, scored, goalsHref }: { factors: Factor[]; scored: boolean; goalsHref: string }) {
  const { known, counts } = effectiveWeights(factors);
  const scaled = scored && known > 0 && known < 0.9995;
  return (
    <div className="flex flex-col gap-1.5">
    <table className="w-full text-[0.8125rem]">
      <caption className="sr-only">Score breakdown</caption>
      <thead className="text-left text-fg-muted">
        <tr>
          <th className="py-1 pr-2 font-medium">Factor</th>
          <th className="py-1 pr-2 text-right font-medium">Value</th>
          <th className="py-1 pr-2 text-right font-medium">Weight</th>
          {scaled ? <th className="py-1 pr-2 text-right font-medium">Counts for</th> : null}
          <th className="py-1 text-right font-medium">Points</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border">
        {factors.map((f) => (
          <tr key={f.factor}>
            <th scope="row" className="py-1 pr-2 text-left font-normal">
              {f.label}
            </th>
            {f.status === "ok" ? (
              <>
                <td className="py-1 pr-2 text-right tabular-nums">{share(f.value)}</td>
                <td className="py-1 pr-2 text-right tabular-nums text-fg-muted">{share(f.weight)}</td>
                {scaled ? (
                  <td className="py-1 pr-2 text-right tabular-nums">{share(String(counts[f.factor] ?? 0))}</td>
                ) : null}
                <td className="py-1 text-right tabular-nums">{scored ? points(f.contribution) : "-"}</td>
              </>
            ) : (
              <td colSpan={scaled ? 4 : 3} className="py-1 text-right text-fg-muted">
                Unavailable: {reasonText(f.reason)}
                {f.reason === "objective_weights_not_set" ? (
                  <>
                    {" "}
                    <Link href={goalsHref} className="text-accent hover:underline">
                      Go to Goals
                    </Link>
                  </>
                ) : null}
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
    {scaled ? (
      <p className="text-[0.75rem] text-fg-muted">
        Only the factors with a value count. Their weights add up to {share(String(known))}, so each is scaled up to
        make 100%: it counts for its weight ÷ {share(String(known))}. Points are the value × what it counts for.
      </p>
    ) : null}
    </div>
  );
}

export default async function Opportunities({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const current = view(query.view);
  const page = pageNumber(query.page);
  const base = `/o/${org}/b/${brand}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(`${base}/opportunities`);
  const [opportunities, total, weights, objectives, audiences, findings, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities", {
        params: { path, query: { status: current, limit: IDEAS_PER_PAGE, offset: offsetOf(page, IDEAS_PER_PAGE) } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities/count", { params: { path, query: { status: current } } })
      .then((r) => data(r).count),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunity-weights", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/findings", {
        params: { path, query: { status: "all", limit: 200 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  // Approvers and viewers read the ideas; owners, admins and marketers change them.
  const canWrite = can(rightsIn(me, org), "planning.write");
  const objectiveName = new Map(objectives.map((o) => [o.id, o.name]));
  const audienceName = new Map(audiences.map((a) => [a.id, a.name]));
  const findingById = new Map(findings.map((f) => [f.id, f]));
  // A goal that has already ended is not offered for new links (one already linked stays).
  const today = todayIn(await brandTimeZone(org, brand));
  const activeObjectives = objectives.filter((o) => o.status === "active" && !goalEnded(o.timeframe_end, today));
  const liveAudiences = audiences.filter((a) => a.status !== "archived");
  const activeFindings = findings.filter((f) => f.status === "active");
  const stale = opportunities.filter((o) => o.score.stale).length;
  const pages = pageOf(total, page, IDEAS_PER_PAGE, opportunities.length, "Ideas");
  const viewQuery = { view: current === "open" ? undefined : current };
  const pageLink = (n: number) => pageHref(`${base}/opportunities`, viewQuery, n);
  // Only the idea being changed (?edit=<id>) carries its edit and rating forms.
  const editing = canWrite ? opportunities.find((o) => o.id === query.edit)?.id : undefined;

  return (
    <>
      <PageHeader
        title="Ideas"
        description="Topics worth posting about, ranked by fixed rules from your goals, research and ratings. Prioritization, not prediction: the score shows fit with what matters to you, not the results an idea will get."
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex flex-col gap-6">
          <div className="flex flex-wrap items-center gap-3">
            <nav aria-label="Idea status" className="mos-segmented">
              {VIEWS.map((v) => (
                <Link
                  key={v}
                  href={v === "open" ? `${base}/opportunities` : `${base}/opportunities?view=${v}`}
                  aria-current={v === current ? "page" : undefined}
                >
                  {VIEW_LABEL[v]}
                </Link>
              ))}
            </nav>
            <Link href={`${base}/opportunities/suggestions`} className="ml-auto text-sm text-accent hover:underline">
              Ask the AI for ideas
            </Link>
          </div>
          <Disclosure label="How the score works" openLabel="Hide how the score works">
            <p className="max-w-prose text-[0.8125rem] text-fg-muted">
              Each idea gets <GlossaryTerm id="opportunity_score">points out of 100</GlossaryTerm> from the factors below,
              each counted by its weight. Scored with {rulesVersion(weights.methodology)}, factor weights{" "}
              {weights.version === 0 ? "at their defaults" : `version ${weights.version}`}. A factor nobody has assessed is
              left out, never counted as zero, and the known factors are scaled up to make the whole score. So the score is
              an average of what is known: rating or linking something that scores below the others lowers it.{" "}
              <GlossaryTerm id="coverage">How much is known</GlossaryTerm> says how much of the weight that can be known has
              information behind it (search demand is not measured yet, so it is left out), and under{" "}
              {share(weights.min_coverage)} there is no score.
            </p>
          </Disclosure>
          {canWrite && stale > 0 ? (
            <InlineAlert
              tone="warning"
              title={`${stale === 1 ? "1 score is" : `${stale} scores are`} out of date: goal weights or findings changed since.`}
            >
              <ActionForm action={rescore.bind(null, org, brand)} submitLabel="Update the scores" variant="secondary" />
            </InlineAlert>
          ) : null}
          {opportunities.length === 0 && page > 1 ? (
            <Card>
              <EmptyState title="No more ideas here">
                <Link className="text-accent hover:underline" href={pageLink(pages.previous ?? 1)}>
                  Back to the last page
                </Link>
              </EmptyState>
            </Card>
          ) : opportunities.length === 0 ? (
            <Card>
              <EmptyState
                title={current === "open" ? "No open ideas" : `Nothing ${VIEW_LABEL[current].toLowerCase()}`}
                icon={current === "open" ? Lightbulb : undefined}
              >
                {current === "open"
                  ? "Add an idea with the form, link the goals and research behind it, and rate it. It is scored straight away."
                  : "Ideas move here when they are planned or rejected."}
              </EmptyState>
            </Card>
          ) : null}
          {opportunities.map((o, i) => (
            <OpportunityCard
              key={o.id}
              o={o}
              rank={current === "open" && o.score.value !== null ? offsetOf(page, IDEAS_PER_PAGE) + i + 1 : null}
              org={org}
              brand={brand}
              names={{ objective: objectiveName, audience: audienceName }}
              audiencesHref={`${base}/audiences`}
              goalsHref={`${base}/objectives`}
              findingById={findingById}
              canWrite={canWrite}
              choices={{
                objective: activeObjectives.map((x) => ({ id: x.id, label: x.name })),
                segment: liveAudiences.map((a) => ({ id: a.id, label: a.name })),
                finding: activeFindings.map((f) => ({ id: f.id, label: `${f.summary} (grade ${f.evidence_grade})` })),
              }}
              editing={o.id === editing}
              editHref={`${pageHref(`${base}/opportunities`, { ...viewQuery, edit: o.id }, page)}#idea-${o.id}`}
              closeHref={`${pageLink(page)}#idea-${o.id}`}
            />
          ))}
          <PageLinks pages={pages} href={pageLink} label="More ideas" previousLabel="Previous ideas" nextLabel="More ideas" />
        </div>

        {canWrite ? (
        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="new-opportunity">
            <h2 id="new-opportunity" className="mb-4 font-medium">
              Add an idea
            </h2>
            <ActionForm action={createOpportunity.bind(null, org, brand)} submitLabel="Add idea" resetOnSuccess>
              <Field id="topic" label="Topic">
                <Input id="topic" name="topic" required maxLength={200} />
              </Field>
              <Field id="description" label="Description">
                <Textarea id="description" name="description" maxLength={5000} />
              </Field>
              <Choices legend="Goals it serves" name="objective" empty="No active goals yet.">
                {activeObjectives.map((o) => ({ id: o.id, label: o.name }))}
              </Choices>
              <Disclosure keepMounted label="Add research, risks and ratings" openLabel="Hide research, risks and ratings">
                <div className="flex flex-col gap-4">
                  <Choices legend="Customer groups" name="segment" empty="No customer groups yet.">
                    {liveAudiences.map((a) => ({ id: a.id, label: a.name }))}
                  </Choices>
                  <Choices legend="Research behind it" name="finding" empty="No active findings yet.">
                    {activeFindings.map((f) => ({ id: f.id, label: `${f.summary} (grade ${f.evidence_grade})` }))}
                  </Choices>
                  <Field id="risks" label="Risks" hint="One per line, at most 10.">
                    <Textarea id="risks" name="risks" maxLength={3100} />
                  </Field>
                  {RATINGS.map((r) => (
                    <RatingSelect
                      key={r}
                      name={r}
                      id={`new-${r}`}
                      blocked={
                        r === "audience_fit" && liveAudiences.length === 0 ? (
                          <>
                            Add a customer group first, then rate the fit.{" "}
                            <Link href={`${base}/audiences`} className="text-accent hover:underline">
                              Customer groups
                            </Link>
                          </>
                        ) : undefined
                      }
                    />
                  ))}
                </div>
              </Disclosure>
            </ActionForm>
          </Card>

          <Card role="region" aria-labelledby="factor-weights">
            <h2 id="factor-weights" className="mb-1 font-medium">
              What counts in the score
            </h2>
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              How much each factor counts. Saving keeps the old weights as an earlier version and rescores the open ideas.
            </p>
            <Disclosure label="Change the weights" openLabel="Hide the weights">
              <WeightAllocator
                objectives={weights.factors.map((f) => ({
                  id: f.factor,
                  name: f.label,
                  raw: f.raw_weight,
                  hint: f.definition,
                }))}
                savedVersion={weights.version}
                savedLabel={weights.version === 0 ? "Using the defaults" : `Current: version ${weights.version}`}
                noun="factor"
                action={saveFactorWeights.bind(null, org, brand)}
                previewRanking={previewFactorWeights.bind(null, org, brand)}
              />
            </Disclosure>
          </Card>
        </div>
        ) : null}
      </div>
    </>
  );
}

function Choices({
  legend,
  name,
  empty,
  chosen = [],
  children,
}: {
  legend: string;
  name: string;
  empty: string;
  chosen?: string[];
  children: { id: string; label: string }[];
}) {
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1 text-[0.8125rem] font-medium">{legend}</legend>
      {children.length === 0 ? <p className="text-[0.8125rem] text-fg-muted">{empty}</p> : null}
      <div className="flex max-h-48 flex-col gap-1.5 overflow-y-auto">
        {children.map((c) => (
          <label key={c.id} className="flex items-start gap-2 text-[0.8125rem]">
            <input type="checkbox" name={name} value={c.id} defaultChecked={chosen.includes(c.id)} className="mt-0.5 shrink-0" />
            <span className="min-w-0 wrap-anywhere">{c.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function OpportunityCard({
  o,
  rank,
  org,
  brand,
  names,
  audiencesHref,
  goalsHref,
  findingById,
  canWrite,
  choices,
  editing,
  editHref,
  closeHref,
}: {
  editing: boolean;
  editHref: string;
  closeHref: string;
  audiencesHref: string;
  goalsHref: string;
  o: Opportunity;
  rank: number | null;
  org: string;
  brand: string;
  names: { objective: Map<string, string>; audience: Map<string, string> };
  findingById: Map<string, { summary: string; evidence_grade: "A" | "B" | "C" | "D"; status: string }>;
  canWrite: boolean;
  choices: Record<"objective" | "segment" | "finding", { id: string; label: string }[]>;
}) {
  const score = points(o.score.value);
  const open = o.status === "new" || o.status === "accepted";
  // What the idea links to stays choosable even when it is no longer active (an archived
  // goal, say), so saving the edit does not drop it unless the box is unticked.
  const withLinked = (list: { id: string; label: string }[], linked: string[], label: (id: string) => string) => [
    ...list,
    ...linked.filter((id) => !list.some((c) => c.id === id)).map((id) => ({ id, label: label(id) })),
  ];
  return (
    <Card role="article" aria-label={o.topic} id={`idea-${o.id}`} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h2 className="font-medium">
            {rank ? <span className="text-fg-muted tabular-nums">{rank}. </span> : null}
            {o.topic}
          </h2>
          {o.description ? <p className="max-w-prose whitespace-pre-line text-sm">{o.description}</p> : null}
          {o.proposed_by_execution_id ? (
            <p className="text-[0.75rem] text-fg-muted">Suggested by the AI, accepted by a person</p>
          ) : null}
        </div>
        <div className="flex flex-col items-end gap-1">
          <p aria-label="Score" className="text-right">
            {score ? (
              <>
                <span className="text-2xl font-semibold tabular-nums">{score}</span>
                <span className="text-[0.8125rem] text-fg-muted"> points</span>
              </>
            ) : (
              <span className="text-sm text-fg-muted">No score</span>
            )}
          </p>
          <p className="text-[0.75rem] text-fg-muted">
            <GlossaryTerm id="coverage">{share(o.score.coverage)} known</GlossaryTerm>
          </p>
          <div className="flex flex-wrap justify-end gap-1.5">
            <Badge tone={STATUS[o.status].tone}>{STATUS[o.status].label}</Badge>
            {o.score.stale ? <Badge tone="warning">Out of date</Badge> : null}
            <RealmBadge realm={o.data_realm} />
          </div>
        </div>
      </div>
      {!score && o.score.reason ? <p className="text-[0.8125rem] text-fg-muted">{reasonText(o.score.reason)}</p> : null}
      <Disclosure>
        <div className="flex flex-col gap-3">
          <Breakdown factors={o.score.factors} scored={score !== null} goalsHref={goalsHref} />
          <dl className="grid gap-x-3 gap-y-1 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
            <dt className="text-fg-muted">Goals</dt>
            <dd>{o.objective_ids.map((id) => names.objective.get(id) ?? "Unknown").join(", ") || "None"}</dd>
            <dt className="text-fg-muted">Customer groups</dt>
            <dd>{o.audience_segment_ids.map((id) => names.audience.get(id) ?? "Unknown").join(", ") || "None"}</dd>
            <dt className="text-fg-muted">Research</dt>
            <dd>
              {o.finding_ids.length === 0 ? (
                "None"
              ) : (
                <ul className="flex flex-col gap-1">
                  {o.finding_ids.map((id) => {
                    const f = findingById.get(id);
                    return (
                      <li key={id}>
                        {f ? f.summary : "A finding"}{" "}
                        {f ? <Badge tone={GRADE_TONE[f.evidence_grade]}>Grade {f.evidence_grade}</Badge> : null}{" "}
                        {f?.status === "archived" ? <Badge>Archived: no longer counts</Badge> : null}
                      </li>
                    );
                  })}
                </ul>
              )}
            </dd>
            {o.risks.length > 0 ? (
              <>
                <dt className="text-fg-muted">Risks</dt>
                <dd>
                  <ul className="list-disc pl-4">
                    {o.risks.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                </dd>
              </>
            ) : null}
          </dl>
        </div>
      </Disclosure>
      {o.status_reason ? <p className="text-[0.8125rem] text-fg-muted">Why: {o.status_reason}</p> : null}
      {canWrite ? (
      <div className="flex flex-wrap items-start gap-3">
        {MOVES[o.status].map((m) =>
          m.to === "rejected" ? (
            <Disclosure key={m.to} label="Reject…" openLabel="Don't reject" className="w-full">
              <ActionForm action={move.bind(null, org, brand, o.id, "rejected")} submitLabel="Reject" variant="secondary">
                <Field id={`reason-${o.id}`} label="Why it is not pursued">
                  <Input id={`reason-${o.id}`} name="reason" required minLength={3} maxLength={500} />
                </Field>
              </ActionForm>
            </Disclosure>
          ) : (
            <ActionForm
              key={m.to}
              action={move.bind(null, org, brand, o.id, m.to)}
              submitLabel={m.label}
              variant="secondary"
              className="flex flex-col gap-2"
            />
          ),
        )}
      </div>
      ) : null}
      {canWrite && open && !editing ? (
        <Link href={editHref} className="text-sm font-medium text-accent hover:underline">
          Edit or rate the idea
        </Link>
      ) : null}
      {canWrite && open && editing ? (
        <Link href={closeHref} className="text-sm text-accent hover:underline">
          Close the edit
        </Link>
      ) : null}
      {canWrite && open && editing ? (
        <Disclosure label="Edit the idea" openLabel="Hide the edit" defaultOpen>
          <ActionForm action={editOpportunity.bind(null, org, brand, o.id)} submitLabel="Save the idea" variant="secondary">
            <Field id={`topic-${o.id}`} label="Topic">
              <Input id={`topic-${o.id}`} name="topic" required maxLength={200} defaultValue={o.topic} />
            </Field>
            <Field id={`description-${o.id}`} label="Description">
              <Textarea id={`description-${o.id}`} name="description" maxLength={5000} defaultValue={o.description ?? ""} />
            </Field>
            <Choices legend="Goals it serves" name="objective" empty="No active goals yet." chosen={o.objective_ids}>
              {withLinked(choices.objective, o.objective_ids, (id) => names.objective.get(id) ?? "A goal")}
            </Choices>
            <Choices legend="Customer groups" name="segment" empty="No customer groups yet." chosen={o.audience_segment_ids}>
              {withLinked(choices.segment, o.audience_segment_ids, (id) => names.audience.get(id) ?? "A customer group")}
            </Choices>
            <Choices legend="Research behind it" name="finding" empty="No active findings yet." chosen={o.finding_ids}>
              {withLinked(choices.finding, o.finding_ids, (id) => findingById.get(id)?.summary ?? "A finding")}
            </Choices>
            <Field id={`risks-${o.id}`} label="Risks" hint="One per line, at most 10.">
              <Textarea id={`risks-${o.id}`} name="risks" maxLength={3100} defaultValue={o.risks.join("\n")} />
            </Field>
          </ActionForm>
        </Disclosure>
      ) : null}
      {canWrite && open && editing ? (
        <Disclosure label="Rate it" openLabel="Hide the ratings" defaultOpen>
          <ActionForm action={rate.bind(null, org, brand, o.id)} submitLabel="Save ratings" variant="secondary">
            {RATINGS.map((r) => (
              <RatingSelect
                key={r}
                name={r}
                id={`${o.id}-${r}`}
                value={o[r]}
                blocked={
                  r === "audience_fit" && o.audience_segment_ids.length === 0 ? (
                    choices.segment.length === 0 ? (
                      <>
                        Add a customer group first, then rate the fit.{" "}
                        <Link href={audiencesHref} className="text-accent hover:underline">
                          Customer groups
                        </Link>
                      </>
                    ) : (
                      "Tick its customer groups under Edit the idea first, then rate the fit."
                    )
                  ) : undefined
                }
              />
            ))}
          </ActionForm>
        </Disclosure>
      ) : null}
    </Card>
  );
}
