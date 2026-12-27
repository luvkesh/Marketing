import { Badge, Card, Disclosure, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  type Candidate,
  CANDIDATE_STATUS,
  candidateSummary,
  OPEN,
  SUGGESTION_STATUS,
  suggestionTitle,
} from "@/lib/opportunity-suggestions";
import { day, type Finding, GRADE_TONE } from "@/lib/research";
import { CONFIDENCE_LABEL } from "@/lib/research-questions";

import { decideCandidate } from "../actions";

type Names = { finding: Map<string, Finding>; objective: Map<string, string>; audience: Map<string, string> };

export default async function OpportunitySuggestion({
  params,
}: {
  params: Promise<{ org: string; brand: string; suggestion: string }>;
}) {
  const { org, brand, suggestion } = await params;
  const timeZone = await brandTimeZone(org, brand);
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/opportunities/suggestions/${suggestion}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [s, findings, objectives, audiences] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunity-suggestions/{suggestion_id}", {
        params: { path: { ...path, suggestion_id: suggestion } },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/findings", {
        params: { path, query: { status: "all", limit: 200 } },
      })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences", { params: { path } }).then((r) => data(r, returnTo)),
  ]);
  const names: Names = {
    finding: new Map(findings.map((f) => [f.id, f])),
    objective: new Map(objectives.map((o) => [o.id, o.name])),
    audience: new Map(audiences.map((a) => [a.id, a.name])),
  };
  const status = SUGGESTION_STATUS[s.status];
  const title = suggestionTitle(s);

  return (
    <>
      {OPEN.includes(s.status) ? <PollRefresh seconds={5} /> : null}
      <p className="mb-2 text-sm">
        <Link href={`${base}/opportunities/suggestions`} className="text-accent hover:underline">
          All suggestions
        </Link>
      </p>
      <PageHeader title={title} description={`Asked ${day(s.created_at, timeZone)}. ${candidateSummary(s)}`} />
      <div className="mb-4 flex flex-wrap gap-2">
        <Badge tone={status.tone}>{status.label}</Badge>
        {s.confidence ? <Badge>{CONFIDENCE_LABEL[s.confidence]}</Badge> : null}
        {s.data_realm !== "live" ? <Badge tone="warning">{s.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
      </div>
      {s.reason ? <p className="mb-4 max-w-prose text-fg-muted">{s.reason}</p> : null}

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex min-w-0 flex-col gap-4">
          {s.summary ? (
            <Card role="region" aria-labelledby="answer">
              <h2 id="answer" className="mb-2 font-medium">
                What the AI found
              </h2>
              <p className="max-w-prose whitespace-pre-line">{s.summary}</p>
              {s.gaps.length > 0 ? (
                <>
                  <h3 className="mt-3 text-[0.8125rem] font-medium">What the findings could not support</h3>
                  <ul className="mt-1 list-disc pl-5 text-[0.8125rem]">
                    {s.gaps.map((g) => (
                      <li key={g}>{g}</li>
                    ))}
                  </ul>
                </>
              ) : null}
            </Card>
          ) : null}
          {s.candidates.length > 0 ? (
            <section aria-labelledby="candidates" className="flex flex-col gap-3">
              <h2 id="candidates" className="font-medium">
                Suggested ideas
              </h2>
              {s.candidates.map((c) => (
                <CandidateCard key={c.index} c={c} names={names} base={base} org={org} brand={brand} suggestion={s.id} timeZone={timeZone} />
              ))}
            </section>
          ) : null}
        </div>

        <Card role="region" aria-labelledby="findings-given" className="self-start">
          <h2 id="findings-given" className="mb-2 font-medium">
            Findings it was given
          </h2>
          <ul className="flex flex-col gap-1 text-[0.8125rem]">
            {s.finding_ids.map((id) => {
              const f = names.finding.get(id);
              return (
                <li key={id}>
                  {f ? `${f.topic}: ${f.summary}` : "A finding that is no longer listed"}
                  {f?.status === "archived" ? <span className="text-fg-muted"> · archived since</span> : null}
                </li>
              );
            })}
          </ul>
        </Card>
      </div>
    </>
  );
}

function CandidateCard({
  c,
  names,
  base,
  org,
  brand,
  suggestion,
  timeZone,
}: {
  c: Candidate;
  names: Names;
  base: string;
  org: string;
  brand: string;
  suggestion: string;
  timeZone: string;
}) {
  const status = CANDIDATE_STATUS[c.status];
  const listed = (ids: string[], map: Map<string, string>) => ids.map((id) => map.get(id) ?? "Unknown").join(", ") || "None";
  return (
    <Card role="article" aria-label={`Suggested idea: ${c.topic}`} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-medium">{c.topic}</h3>
          <p className="max-w-prose whitespace-pre-line">{c.description}</p>
        </div>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <dl className="grid gap-x-3 gap-y-1 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
        <dt className="text-fg-muted">Rests on</dt>
        <dd>
          <ul className="flex flex-col gap-1">
            {c.finding_ids.map((id) => {
              const f = names.finding.get(id);
              return (
                <li key={id}>
                  {f ? f.summary : "A finding that is no longer listed"}{" "}
                  {f ? <Badge tone={GRADE_TONE[f.evidence_grade]}>Grade {f.evidence_grade}</Badge> : null}
                </li>
              );
            })}
          </ul>
        </dd>
        <dt className="text-fg-muted">Goals</dt>
        <dd>{listed(c.objective_ids, names.objective)}</dd>
        <dt className="text-fg-muted">Customer groups</dt>
        <dd>{listed(c.audience_segment_ids, names.audience)}</dd>
        <dt className="text-fg-muted">Risks</dt>
        <dd>
          {c.risks.length === 0 ? (
            "None named"
          ) : (
            <ul className="list-disc pl-5">
              {c.risks.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          )}
        </dd>
      </dl>
      {c.warnings.map((w) => (
        <InlineAlert key={w} tone="warning" title={w} />
      ))}
      {c.issues.length > 0 ? (
        <ul className="list-disc pl-5 text-[0.8125rem] text-danger">
          {c.issues.map((i) => (
            <li key={i}>{i}</li>
          ))}
        </ul>
      ) : null}
      {c.status === "pending" ? (
        <div className="flex flex-wrap items-start gap-4">
          {c.issues.length === 0 ? (
            <ActionForm
              action={decideCandidate.bind(null, org, brand, suggestion, c.index, true)}
              submitLabel="Accept as an idea"
            />
          ) : null}
          <Disclosure label="Reject…" openLabel="Reject…">
            <ActionForm
              action={decideCandidate.bind(null, org, brand, suggestion, c.index, false)}
              submitLabel="Reject"
              variant="secondary"
            >
              <Field id={`note-${c.index}`} label="Why (optional)">
                <Input id={`note-${c.index}`} name="note" maxLength={500} />
              </Field>
            </ActionForm>
          </Disclosure>
        </div>
      ) : (
        <p className="text-[0.8125rem] text-fg-muted">
          {c.status === "accepted" ? "Accepted" : "Rejected"} by a person{c.decided_at ? ` on ${day(c.decided_at, timeZone)}` : ""}
          {c.note ? `: ${c.note}` : "."}
          {c.opportunity_id ? (
            <>
              {" "}
              <Link href={`${base}/opportunities`} className="text-accent hover:underline">
                See it in Ideas
              </Link>
            </>
          ) : null}
        </p>
      )}
    </Card>
  );
}
