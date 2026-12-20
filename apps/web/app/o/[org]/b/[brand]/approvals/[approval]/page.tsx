import { Badge, Card, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import {
  contentEntries,
  DECIDING_ROLES,
  requesterLabel,
  ownRequest,
  OWN_REQUEST_NOTE,
  STATUS_LABEL,
  STATUS_TONE,
  timeLeft,
} from "@/lib/approvals";
import { formatMinor } from "@/lib/money";
import { actionName } from "@/lib/names";

import { decideApproval } from "../actions";

/**
 * One request on one page, made to fit a phone: where a link in the daily digest lands
 * after sign-in. The link itself decides nothing; the buttons here are the same decision
 * as on the Approvals page.
 */
export default async function ApprovalRequest({
  params,
}: {
  params: Promise<{ org: string; brand: string; approval: string }>;
}) {
  const { org, brand, approval } = await params;
  const list = `/o/${org}/b/${brand}/approvals`;
  const here = `${list}/${approval}`;
  const client = await api(here);
  const [me, a] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals/{approval_id}", {
        params: { path: { org_id: org, brand_id: brand, approval_id: approval } },
      })
      .then((r) => data(r, here)),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canDecide = DECIDING_ROLES.includes(role);
  const request = a.action_request;
  const label = actionName(request.action_type);
  const content = [
    ...contentEntries(request.payload),
    ...contentEntries(request.target_ref).map(([k, v]): [string, string] => [`target ${k}`, v]),
  ];

  return (
    <>
      <PageHeader title={label} description="One request from your AI team. It goes ahead only with your yes." />
      <div className="flex max-w-xl flex-col gap-3">
        <Card role="region" aria-label={`${label} request`} className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={STATUS_TONE[a.status]}>{STATUS_LABEL[a.status]}</Badge>
            {a.status === "pending" ? (
              <span className="text-[13px] text-fg-muted">{timeLeft(a.expires_at, new Date())}</span>
            ) : null}
          </div>
          <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[10rem_1fr]">
            <dt className="text-fg-muted">Asked by</dt>
            <dd>{requesterLabel(request.requester_type, request.requester_ref, me.id)}</dd>
            {request.estimated_cost_minor !== null && request.currency ? (
              <>
                <dt className="text-fg-muted">Estimated cost</dt>
                <dd>{formatMinor(request.estimated_cost_minor, request.currency)}</dd>
              </>
            ) : null}
            <dt className="text-fg-muted">Why it waits</dt>
            <dd>
              <ul>
                {request.reasons.map((r) => (
                  <li key={`${r.step}-${r.code}`}>{r.message}</li>
                ))}
              </ul>
            </dd>
            {a.comment ? (
              <>
                <dt className="text-fg-muted">Comment</dt>
                <dd>{a.comment}</dd>
              </>
            ) : null}
          </dl>
          <section aria-label="Content to approve" className="rounded-md border border-border p-3">
            <h2 className="mb-2 text-[13px] font-medium text-fg-muted">What you are approving</h2>
            <dl className="flex flex-col gap-2 text-sm">
              {content.map(([k, v]) => (
                <div key={k}>
                  <dt className="text-[12px] uppercase tracking-wide text-fg-muted">{k}</dt>
                  <dd className="whitespace-pre-wrap break-words">{v}</dd>
                </div>
              ))}
            </dl>
          </section>
          {a.status !== "pending" ? (
            <InlineAlert tone="info" title={`This request is ${STATUS_LABEL[a.status].toLowerCase()}. There is nothing left to decide.`} />
          ) : !canDecide ? (
            <p className="text-[13px] text-fg-muted">Owners, admins and approvers decide these.</p>
          ) : ownRequest(request, me.id) ? (
            <p className="text-[13px] text-fg-muted">{OWN_REQUEST_NOTE}</p>
          ) : (
            <div className="flex flex-col gap-4">
              <ActionForm
                action={decideApproval.bind(null, org, brand, a.id, "approve")}
                submitLabel="Approve"
                className="flex flex-col gap-2"
              >
                <Field id="approve-comment" label="Comment (optional)">
                  <Input id="approve-comment" name="comment" maxLength={1000} />
                </Field>
              </ActionForm>
              <ActionForm
                action={decideApproval.bind(null, org, brand, a.id, "reject")}
                submitLabel="Reject"
                variant="secondary"
                className="flex flex-col gap-2"
              >
                <Field id="reject-comment" label="Reason" hint="The AI and the team see why.">
                  <Input id="reject-comment" name="comment" maxLength={1000} required />
                </Field>
              </ActionForm>
            </div>
          )}
        </Card>
        <p className="text-sm">
          <Link className="font-medium text-accent underline" href={list}>
            See everything that is waiting
          </Link>
        </p>
      </div>
    </>
  );
}
