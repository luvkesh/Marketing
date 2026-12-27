import { Badge, Card, Field, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { day, GRADE_TONE, KIND_LABEL, type Source } from "@/lib/research";
import {
  AGENT_LABEL,
  CONFIDENCE_LABEL,
  INTENT_LABEL,
  OPEN,
  type Proposal,
  PROPOSAL_STATUS,
  proposalSummary,
  questionStatus,
} from "@/lib/research-questions";

import { decideProposal } from "../actions";

export default async function ResearchQuestion({
  params,
}: {
  params: Promise<{ org: string; brand: string; question: string }>;
}) {
  const { org, brand, question } = await params;
  const timeZone = await brandTimeZone(org, brand);
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/research/questions/${question}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [q, sources] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/questions/{question_id}", {
        params: { path: { ...path, question_id: question } },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources", { params: { path, query: { limit: 200 } } })
      .then((r) => data(r, returnTo)),
  ]);
  const byId = new Map(sources.map((s) => [s.id, s]));
  const status = questionStatus(q);

  return (
    <>
      {OPEN.includes(q.status) ? <PollRefresh seconds={5} /> : null}
      <p className="mb-2 text-sm">
        <Link href={`${base}/research/questions`} className="text-accent hover:underline">
          All questions
        </Link>
      </p>
      <PageHeader title={q.question} description={`Asked ${day(q.created_at, timeZone)}. ${proposalSummary(q)}`} />
      <div className="mb-4 flex flex-wrap gap-2">
        <Badge tone={status.tone}>{status.label}</Badge>
        <Badge>{AGENT_LABEL[q.agent_key]}</Badge>
        {q.confidence ? <Badge>{CONFIDENCE_LABEL[q.confidence]}</Badge> : null}
        {q.data_realm !== "live" ? <Badge tone="warning">{q.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
      </div>
      {q.reason ? <p className="mb-4 max-w-prose text-fg-muted">{q.reason}</p> : null}

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex min-w-0 flex-col gap-4">
          {q.summary ? (
            <Card role="region" aria-labelledby="answer">
              <h2 id="answer" className="mb-2 font-medium">
                The agent&rsquo;s answer
              </h2>
              <p className="max-w-prose whitespace-pre-line">{q.summary}</p>
              {q.gaps.length > 0 ? (
                <>
                  <h3 className="mt-3 text-[0.8125rem] font-medium">What the sources could not answer</h3>
                  <ul className="mt-1 list-disc pl-5 text-[0.8125rem]">
                    {q.gaps.map((g) => (
                      <li key={g}>{g}</li>
                    ))}
                  </ul>
                </>
              ) : null}
            </Card>
          ) : null}
          {q.proposals.length > 0 ? (
            <section aria-labelledby="proposals" className="flex flex-col gap-3">
              <h2 id="proposals" className="font-medium">
                Proposed findings
              </h2>
              {q.proposals.map((p) => (
                <ProposalCard key={p.index} p={p} sources={byId} base={base} org={org} brand={brand} question={q.id} timeZone={timeZone} />
              ))}
            </section>
          ) : null}
        </div>

        <Card role="region" aria-labelledby="sources-given" className="self-start">
          <h2 id="sources-given" className="mb-2 font-medium">
            Sources it could read
          </h2>
          <ul className="flex flex-col gap-1 text-[0.8125rem]">
            {q.source_ids.map((id) => {
              const s = byId.get(id);
              return (
                <li key={id}>
                  {s ? s.title : "A source that is no longer listed"}
                  {s ? (
                    <span className="text-fg-muted">
                      {" "}
                      · {KIND_LABEL[s.kind] ?? s.kind} · up to grade {s.max_grade}
                    </span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </Card>
      </div>
    </>
  );
}

function ProposalCard({
  p,
  sources,
  base,
  org,
  brand,
  question,
  timeZone,
}: {
  p: Proposal;
  sources: Map<string, Source>;
  base: string;
  org: string;
  brand: string;
  question: string;
  timeZone: string;
}) {
  const status = PROPOSAL_STATUS[p.status];
  return (
    <Card role="article" aria-label={`Proposed: ${p.topic}`} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-medium">{p.topic}</h3>
          <p className="max-w-prose">{p.summary}</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Badge tone={GRADE_TONE[p.evidence_grade]}>Grade {p.evidence_grade}</Badge>
          {p.intent ? <Badge tone="accent">{INTENT_LABEL[p.intent] ?? p.intent}</Badge> : null}
          <Badge>Relevance {p.relevance}%</Badge>
          <Badge tone={status.tone}>{status.label}</Badge>
        </div>
      </div>
      {p.queries && p.queries.length > 0 ? (
        <div>
          <h4 className="text-[0.8125rem] font-medium">Search queries in this topic</h4>
          <ul aria-label="Search queries in this topic" className="mt-1 flex flex-wrap gap-1.5 text-[0.8125rem]">
            {p.queries.map((query) => (
              <li key={query} className="rounded border border-border px-1.5 py-0.5">
                {query}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div>
        <h4 className="text-[0.8125rem] font-medium">Cites</h4>
        <ol className="mt-1 flex list-decimal flex-col gap-1 pl-5 text-[0.8125rem]">
          {p.citations.map((c) => (
            <li key={c.source_id}>
              {sources.get(c.source_id)?.title ?? "A source that is no longer listed"}
              {c.locator ? <span className="text-fg-muted"> · {c.locator}</span> : null}
              {c.quote ? <blockquote className="mt-1 border-l-2 border-border pl-2 text-fg-muted">{c.quote}</blockquote> : null}
            </li>
          ))}
        </ol>
      </div>
      {p.issues.length > 0 ? (
        <ul className="list-disc pl-5 text-[0.8125rem] text-danger">
          {p.issues.map((i) => (
            <li key={i}>{i}</li>
          ))}
        </ul>
      ) : null}
      {p.status === "pending" ? (
        <div className="flex flex-wrap items-start gap-4">
          {p.issues.length === 0 ? (
            <ActionForm action={decideProposal.bind(null, org, brand, question, p.index, true)} submitLabel="Accept as a finding" />
          ) : null}
          <details>
            <summary className="cursor-pointer text-[0.8125rem] text-accent">Reject…</summary>
            <div className="mt-2">
              <ActionForm
                action={decideProposal.bind(null, org, brand, question, p.index, false)}
                submitLabel="Reject"
                variant="secondary"
              >
                <Field id={`note-${p.index}`} label="Why (optional)">
                  <Input id={`note-${p.index}`} name="note" maxLength={500} />
                </Field>
              </ActionForm>
            </div>
          </details>
        </div>
      ) : (
        <p className="text-[0.8125rem] text-fg-muted">
          {p.status === "accepted" ? "Accepted" : "Rejected"} by a person{p.decided_at ? ` on ${day(p.decided_at, timeZone)}` : ""}
          {p.note ? `: ${p.note}` : "."}
          {p.finding_id ? (
            <>
              {" "}
              <Link href={`${base}/research`} className="text-accent hover:underline">
                See it in research
              </Link>
            </>
          ) : null}
        </p>
      )}
    </Card>
  );
}
