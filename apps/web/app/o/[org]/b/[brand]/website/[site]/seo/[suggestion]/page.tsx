import { Badge, Card, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import type { FormState } from "@/lib/form";
import { day } from "@/lib/research";
import { CONFIDENCE_LABEL } from "@/lib/research-questions";
import {
  before,
  EVIDENCE_LABEL,
  evidenceByRef,
  fieldLabel,
  OPEN,
  PROPOSAL_STATUS,
  proposalSummary,
  SEO_STATUS,
  type SeoEvidence,
  type SeoProposal,
} from "@/lib/seo";
import { can, rightsIn } from "@/lib/roles";

import { decideSeo } from "../../../actions";

/** One request for search suggestions (SEO proposals): what the strategist suggested, the
 * evidence it cites, and a person's decision on each. */
export default async function SeoRequest({
  params,
}: {
  params: Promise<{ org: string; brand: string; site: string; suggestion: string }>;
}) {
  const { org, brand, site: siteId, suggestion } = await params;
  const timeZone = await brandTimeZone(org, brand);
  const siteHref = `/o/${org}/b/${brand}/website/${siteId}`;
  const returnTo = `${siteHref}/seo/${suggestion}`;
  const path = { org_id: org, brand_id: brand, site_id: siteId };
  const client = await api(returnTo);
  const [me, site, s] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/seo-suggestions/{suggestion_id}", {
        params: { path: { ...path, suggestion_id: suggestion } },
      })
      .then((r) => data(r, returnTo)),
  ]);
  const rights = rightsIn(me, org);
  const canDecide = can(rights, "creative.write") && site.status === "active";
  const evidence = evidenceByRef(s);
  const status = SEO_STATUS[s.status];

  return (
    <>
      {OPEN.includes(s.status) ? <PollRefresh seconds={5} /> : null}
      <p className="mb-2 text-sm">
        <Link href={`${siteHref}/seo`} className="text-accent hover:underline">
          All search suggestions
        </Link>
      </p>
      <PageHeader title={`Search suggestions for ${site.name}`} description={`Asked ${day(s.created_at, timeZone)}. ${proposalSummary(s)}`} />
      <div className="mb-4 flex flex-wrap gap-2">
        <Badge tone={status.tone}>{status.label}</Badge>
        {s.confidence ? <Badge>{CONFIDENCE_LABEL[s.confidence]}</Badge> : null}
        {s.data_realm !== "live" ? <Badge tone="warning">{s.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
      </div>
      {s.reason ? <p className="mb-4 max-w-prose text-fg-muted">{s.reason}</p> : null}

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-w-0 flex-col gap-4">
          {s.status === "answered" && s.proposals.length === 0 ? (
            <Card>
              <p>No suggestions: nothing in the evidence called for a new title or description.</p>
            </Card>
          ) : null}
          {s.proposals.length > 0 ? (
            <section aria-labelledby="proposals" className="flex flex-col gap-3">
              <h2 id="proposals" className="font-medium">
                Suggestions
              </h2>
              {s.proposals.map((p, index) => (
                <ProposalCard
                  key={`${p.page_ref}-${index}`}
                  p={p}
                  index={index}
                  evidence={evidence}
                  action={(accept) => decideSeo.bind(null, org, brand, siteId, s.id, index, accept)}
                  canDecide={canDecide}
                  changeHref={p.change_id ? `${siteHref}/changes/${p.change_id}` : null}
                  timeZone={timeZone}
                />
              ))}
            </section>
          ) : null}
          {s.gaps.length > 0 ? (
            <Card role="region" aria-labelledby="gaps">
              <h2 id="gaps" className="mb-2 font-medium">
                What more evidence would have helped
              </h2>
              <ul className="list-disc pl-5 text-[0.8125rem]">
                {s.gaps.map((g) => (
                  <li key={g}>{g}</li>
                ))}
              </ul>
            </Card>
          ) : null}
        </div>

        <Card role="region" aria-labelledby="given" className="flex flex-col gap-3 self-start">
          <h2 id="given" className="font-medium">
            What it was given
          </h2>
          <p className="text-[0.8125rem] text-fg-muted">
            The pages as your website editor had them when you asked, and what was known about them.
          </p>
          <ul className="flex flex-col gap-3 text-[0.8125rem]" data-testid="seo-pages">
            {s.pages.map((page) => (
              <li key={page.ref}>
                <p className="font-medium">{page.path}</p>
                <ul className="mt-1 flex flex-col gap-1">
                  {page.evidence.map((e) => (
                    <EvidenceLine key={e.ref} e={e} />
                  ))}
                  {page.evidence.length === 0 ? <li className="text-fg-muted">Nothing found about this page.</li> : null}
                </ul>
              </li>
            ))}
          </ul>
          {s.site_evidence.length > 0 ? (
            <>
              <h3 className="text-[0.8125rem] font-medium">About the whole site</h3>
              <ul className="flex flex-col gap-1 text-[0.8125rem]">
                {s.site_evidence.map((e) => (
                  <EvidenceLine key={e.ref} e={e} />
                ))}
              </ul>
            </>
          ) : null}
        </Card>
      </div>
    </>
  );
}

function EvidenceLine({ e }: { e: SeoEvidence }) {
  return (
    <li>
      <span className="text-fg-muted">{EVIDENCE_LABEL[e.kind]}: </span>
      {e.text}
    </li>
  );
}

function ProposalCard({
  p,
  index,
  evidence,
  action,
  canDecide,
  changeHref,
  timeZone,
}: {
  p: SeoProposal;
  index: number;
  evidence: Map<string, SeoEvidence>;
  action: (accept: boolean) => (state: FormState, form: FormData) => Promise<FormState>;
  canDecide: boolean;
  changeHref: string | null;
  timeZone: string;
}) {
  const status = PROPOSAL_STATUS[p.status];
  return (
    <Card role="article" aria-label={`Suggestion for ${p.path ?? p.page_ref}`} className="flex flex-col gap-3" data-testid="seo-proposal">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="font-medium">{p.path ?? p.page_ref}</h3>
        <div className="flex flex-wrap gap-2">
          <Badge>{CONFIDENCE_LABEL[p.confidence]}</Badge>
          <Badge tone={status.tone}>{status.label}</Badge>
        </div>
      </div>
      <dl className="grid gap-x-3 gap-y-2 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
        {p.fields.map((f) => (
          <div key={f.name} className="contents">
            <dt className="text-fg-muted">{fieldLabel(f.name)}</dt>
            <dd>
              <p>
                <span className="text-fg-muted">Now: </span>
                {before(f.before)}
              </p>
              <p>
                <span className="text-fg-muted">Suggested: </span>
                <span className="font-medium">{f.value}</span>{" "}
                <span className="text-fg-muted">({f.value.length} characters)</span>
              </p>
            </dd>
          </div>
        ))}
        <dt className="text-fg-muted">Why</dt>
        <dd className="max-w-prose">{p.rationale}</dd>
        <dt className="text-fg-muted">Evidence</dt>
        <dd>
          <ul className="flex flex-col gap-1">
            {p.evidence.map((ref) => {
              const e = evidence.get(ref);
              return e ? <EvidenceLine key={ref} e={e} /> : <li key={ref}>Evidence it was not given ({ref})</li>;
            })}
          </ul>
        </dd>
      </dl>
      {p.warnings.map((w) => (
        <InlineAlert key={w} tone="warning" title={w.startsWith("unsupported_number:") ? `Check this number: ${w.split(": ")[1]}` : w}>
          Nothing the strategist was given states it.
        </InlineAlert>
      ))}
      {p.issues.length > 0 ? (
        <ul className="list-disc pl-5 text-[0.8125rem] text-danger">
          {p.issues.map((i) => (
            <li key={i}>{i}</li>
          ))}
        </ul>
      ) : null}
      {p.status === "pending" ? (
        canDecide ? (
          <div className="flex flex-wrap items-start gap-4">
            {p.issues.length === 0 ? <ActionForm action={action(true)} submitLabel="Draft this change" /> : null}
            <details>
              <summary className="cursor-pointer text-[0.8125rem] text-accent">Reject…</summary>
              <div className="mt-2">
                <ActionForm action={action(false)} submitLabel="Reject" variant="secondary">
                  <Field id={`note-${index}`} label="Why (optional)">
                    <Input id={`note-${index}`} name="note" maxLength={500} />
                  </Field>
                </ActionForm>
              </div>
            </details>
          </div>
        ) : (
          <p className="text-[0.8125rem] text-fg-muted">Your Super Admin, admins and marketers decide on suggestions.</p>
        )
      ) : (
        <p className="text-[0.8125rem] text-fg-muted">
          {p.status === "accepted" ? "Drafted as a change" : "Rejected"} by a person{p.decided_at ? ` on ${day(p.decided_at, timeZone)}` : ""}
          {p.note ? `: ${p.note}` : "."}
          {changeHref ? (
            <>
              {" "}
              <Link href={changeHref} className="text-accent hover:underline">
                See the change
              </Link>
            </>
          ) : null}
        </p>
      )}
    </Card>
  );
}
