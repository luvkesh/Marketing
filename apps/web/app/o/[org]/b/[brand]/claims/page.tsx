import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { can, rightsIn } from "@/lib/roles";
import { ClaimFields } from "@/components/claim-fields";
import { MoreFields } from "@/components/more-fields";
import { SelfApproveTick } from "@/components/self-approve-form";
import { api, data } from "@/lib/api";
import { SELF_APPROVED_LABEL } from "@/lib/approvals";
import {
  CLAIM_DONE,
  CLAIM_SELF_APPROVE_NOTE,
  CLAIM_STATUS_LABEL,
  CLAIM_STATUS_TONE,
  claimDecision,
  evidenceKindLabel,
  evidenceText,
  validLine,
} from "@/lib/claims";
import { doneNotice } from "@/lib/done-notice";

import { createClaim, decideClaim, editClaim, submitClaim } from "./actions";

const ORDER = ["pending_approval", "draft", "rejected", "approved", "retired"];

export default async function Claims({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const done = doneNotice((await searchParams).done, CLAIM_DONE);
  const client = await api(`/o/${org}/b/${brand}/claims`);
  const [listed, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  // Writers draft and send statements; approvers decide them.
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "guidelines.write");
  const canApprove = can(rights, "claims.approve");
  const claims = [...listed].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  return (
    <>
      <PageHeader
        title="Approved statements"
        description="The only facts and promises your content may state. Each needs evidence, or a note that there is none, before a person approves it."
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-w-0 flex-col gap-3">
          {done ? <InlineAlert tone="success" title={done} /> : null}
          {claims.length === 0 ? (
            <Card>
              <EmptyState title="No approved statements yet">Add statements such as awards, guarantees or price promises.</EmptyState>
            </Card>
          ) : null}
          {claims.map((c) => {
            const decision = claimDecision(c, canApprove);
            return (
              <Card key={c.id} id={`claim-${c.id}`} className="flex flex-col gap-3 scroll-mt-20" data-testid="claim">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <p className="min-w-0 max-w-prose wrap-anywhere">{c.claim_text}</p>
                  <div className="flex flex-wrap gap-1">
                    <Badge tone={CLAIM_STATUS_TONE[c.status] ?? "neutral"}>{CLAIM_STATUS_LABEL[c.status] ?? c.status}</Badge>
                    {c.self_approved ? <Badge tone="info">{SELF_APPROVED_LABEL}</Badge> : null}
                  </div>
                </div>
                <div className="text-[0.8125rem] text-fg-muted">
                  {c.evidence.length > 0 ? (
                    <ul className="list-disc pl-5">
                      {c.evidence.map((e, i) => (
                        <li key={i} className="wrap-anywhere">
                          <span className="font-medium">{evidenceKindLabel(String(e.kind))}:</span> {String(e.ref)}
                          {e.description ? ` — ${String(e.description)}` : ""}
                        </li>
                      ))}
                    </ul>
                  ) : c.no_evidence_acknowledged ? (
                    <Badge tone="warning">No evidence (noted)</Badge>
                  ) : (
                    <Badge tone="warning">Evidence missing</Badge>
                  )}
                  {c.disclosure ? <p className="mt-1 wrap-anywhere">Small print: {c.disclosure}</p> : null}
                  {c.markets.length ? <p className="mt-1">Countries: {c.markets.join(", ")}</p> : null}
                  {c.valid_from || c.valid_to ? (
                    <p className="mt-1">
                      {validLine(c.valid_from, c.valid_to)}
                    </p>
                  ) : null}
                  {c.decision_note ? <p className="mt-1 wrap-anywhere">Reviewer&apos;s note: {c.decision_note}</p> : null}
                </div>
                {canWrite && (c.status === "draft" || c.status === "rejected") ? (
                  <div className="flex flex-col gap-3">
                    <ActionForm action={submitClaim.bind(null, org, brand, c.id)} submitLabel="Send for approval" className="flex flex-col gap-2" />
                    <MoreFields label="Edit">
                      <div>
                        <ActionForm action={editClaim.bind(null, org, brand, c.id)} submitLabel="Save changes" variant="secondary">
                          <ClaimFields
                            id={`edit-${c.id}`}
                            defaults={{
                              claim_text: c.claim_text,
                              disclosure: c.disclosure,
                              evidence: evidenceText(c.evidence),
                              markets: c.markets.join(", "),
                              no_evidence_acknowledged: c.no_evidence_acknowledged,
                              valid_from: c.valid_from,
                              valid_to: c.valid_to,
                            }}
                          />
                        </ActionForm>
                      </div>
                    </MoreFields>
                  </div>
                ) : null}
                {decision === "someone_else" ? (
                  // The writer of a statement does not decide it while someone else can (the API refuses), so no button that would fail.
                  <p className="text-[0.8125rem] text-fg-muted">Someone else on your team needs to approve this one.</p>
                ) : null}
                {decision === "self_approve" ? (
                  // A one-person team approves its own statement behind the tick (ADR-030); rejecting stays with someone else.
                  <ActionForm action={decideClaim.bind(null, org, brand, c.id, "approve")} submitLabel="Approve" className="flex flex-col gap-2">
                    <Field id={`approve-${c.id}`} label="Note (optional)">
                      <Input id={`approve-${c.id}`} name="note" maxLength={2000} />
                    </Field>
                    <SelfApproveTick id={`self-approve-${c.id}`} note={CLAIM_SELF_APPROVE_NOTE} />
                  </ActionForm>
                ) : null}
                {decision === "decide" ? (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <ActionForm action={decideClaim.bind(null, org, brand, c.id, "approve")} submitLabel="Approve" className="flex flex-col gap-2">
                      <Field id={`approve-${c.id}`} label="Note (optional)">
                        <Input id={`approve-${c.id}`} name="note" maxLength={2000} />
                      </Field>
                    </ActionForm>
                    <ActionForm action={decideClaim.bind(null, org, brand, c.id, "reject")} submitLabel="Reject" variant="secondary" className="flex flex-col gap-2">
                      <Field id={`reject-${c.id}`} label="Why (optional)">
                        <Input id={`reject-${c.id}`} name="note" maxLength={2000} />
                      </Field>
                    </ActionForm>
                  </div>
                ) : null}
                {canApprove && c.status === "approved" ? (
                  <ActionForm action={decideClaim.bind(null, org, brand, c.id, "retire")} submitLabel="Retire" variant="secondary" className="flex flex-col gap-2" />
                ) : null}
              </Card>
            );
          })}
        </div>
        {canWrite ? (
          <Card>
            <h2 className="mb-4 font-medium">New statement</h2>
            <ActionForm action={createClaim.bind(null, org, brand)} submitLabel="Save draft" resetOnSuccess>
              <ClaimFields id="new" />
            </ActionForm>
          </Card>
        ) : null}
      </div>
    </>
  );
}
