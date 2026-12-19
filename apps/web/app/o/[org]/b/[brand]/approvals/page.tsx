import { Badge, Card, cn, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import { Inbox } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  APPROVAL_STATUSES,
  contentEntries,
  decidedMessage,
  DECIDING_ROLES,
  OUTCOME_LABEL,
  outcomeLink,
  outcomeText,
  requesterLabel,
  STATUS_LABEL,
  STATUS_TONE,
  statusFrom,
  timeLeft,
} from "@/lib/approvals";
import { formatMinor } from "@/lib/money";
import { actionName, departmentName } from "@/lib/names";
import { dateTime } from "@/lib/when";

import { decideApproval } from "./actions";

const DECIDED_LABEL: Record<string, string> = { approved: "Approved", rejected: "Rejected" };

export default async function Approvals({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ status?: string | string[]; decided?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const status = statusFrom(query.status);
  const decided = decidedMessage(query.decided);
  const base = `/o/${org}/b/${brand}/approvals`;
  const client = await api(base);
  const [timeZone, me, approvals] = await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/me").then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals", {
        params: { path: { org_id: org, brand_id: brand }, query: { status } },
      })
      .then((r) => data(r)),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canDecide = DECIDING_ROLES.includes(role);
  const now = new Date();
  const when = (iso: string) => dateTime(iso, timeZone);

  return (
    <>
      <PageHeader
        title="Approvals"
        description="What your AI team wants to do next. Nothing here goes ahead without your yes. If it changes after you approve, it must ask again, and each request expires after 48 hours."
      />
      <nav aria-label="Approval status" className="mb-6 flex gap-1 overflow-x-auto border-b border-border">
        {APPROVAL_STATUSES.map((s) => (
          <Link
            key={s}
            href={`${base}?status=${s}`}
            aria-current={s === status ? "page" : undefined}
            className={cn(
              "-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm",
              s === status ? "border-accent font-medium" : "border-transparent text-fg-muted hover:text-fg",
            )}
          >
            {STATUS_LABEL[s]}
          </Link>
        ))}
      </nav>
      <div className="flex max-w-4xl flex-col gap-3">
        {decided ? <InlineAlert tone="success" title={decided} /> : null}
        {approvals.length === 0 ? (
          <Card>
            <EmptyState
              icon={Inbox}
              title={status === "pending" ? "Nothing is waiting for approval" : `No ${STATUS_LABEL[status].toLowerCase()} requests`}
            >
              When the AI prepares something its permissions do not let it do alone, it waits here for you.
            </EmptyState>
          </Card>
        ) : null}
        {approvals.map((a) => {
          const request = a.action_request;
          const label = actionName(request.action_type);
          const content = [
            ...contentEntries(request.payload),
            ...contentEntries(request.target_ref).map(([k, v]): [string, string] => [`target ${k}`, v]),
          ];
          return (
            <Card key={a.id} role="region" aria-label={`${label} request`} className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-medium">{label}</h2>
                <Badge tone={STATUS_TONE[a.status]}>{STATUS_LABEL[a.status]}</Badge>
                {a.status === "pending" ? (
                  <span className="text-[13px] text-fg-muted">{timeLeft(a.expires_at, now)}</span>
                ) : null}
              </div>
              <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[10rem_1fr]">
                <dt className="text-fg-muted">Asked by</dt>
                <dd>{requesterLabel(request.requester_type, request.requester_ref)}</dd>
                {request.estimated_cost_minor !== null && request.currency ? (
                  <>
                    <dt className="text-fg-muted">Estimated cost</dt>
                    <dd>{formatMinor(request.estimated_cost_minor, request.currency)}</dd>
                  </>
                ) : null}
                <dt className="text-fg-muted">{a.status === "pending" ? "Why it waits" : "Why it needed a yes"}</dt>
                <dd>
                  <ul>
                    {request.reasons.map((r) => (
                      <li key={`${r.step}-${r.code}`}>{r.message}</li>
                    ))}
                  </ul>
                </dd>
                {a.decided_at ? (
                  <>
                    <dt className="text-fg-muted">{DECIDED_LABEL[a.status] ?? "Closed"}</dt>
                    <dd>{when(a.decided_at)}</dd>
                  </>
                ) : null}
                {a.outcome ? (
                  <>
                    <dt className="text-fg-muted">What happened</dt>
                    <dd data-testid="approval-outcome" className="flex flex-wrap items-center gap-2">
                      <Badge tone={outcomeText(a.outcome, when).tone}>{OUTCOME_LABEL[a.outcome.state]}</Badge>
                      <span>{outcomeText(a.outcome, when).text}</span>
                      {outcomeLink(a.outcome) ? (
                        <a
                          className="text-accent hover:underline"
                          href={outcomeLink(a.outcome)!}
                          rel="noreferrer"
                          target="_blank"
                        >
                          Open it
                        </a>
                      ) : null}
                    </dd>
                  </>
                ) : null}
                {a.comment ? (
                  <>
                    <dt className="text-fg-muted">Comment</dt>
                    <dd>{a.comment}</dd>
                  </>
                ) : null}
              </dl>
              <section aria-label="Content to approve" className="rounded-md border border-border p-3">
                <h3 className="mb-2 text-[13px] font-medium text-fg-muted">What you are approving</h3>
                <dl className="flex flex-col gap-2 text-sm">
                  {content.map(([k, v]) => (
                    <div key={k}>
                      <dt className="text-[12px] uppercase tracking-wide text-fg-muted">{k}</dt>
                      <dd className="whitespace-pre-wrap break-words">{v}</dd>
                    </div>
                  ))}
                </dl>
              </section>
              <Disclosure>
                <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[10rem_1fr]">
                  <dt className="text-fg-muted">Action</dt>
                  <dd className="font-mono text-[12px]">{request.action_type}</dd>
                  <dt className="text-fg-muted">Department</dt>
                  <dd>{departmentName(request.department)}</dd>
                  {request.channel ? (
                    <>
                      <dt className="text-fg-muted">Channel</dt>
                      <dd>{request.channel}</dd>
                    </>
                  ) : null}
                  {request.requester_type === "agent" ? (
                    <>
                      <dt className="text-fg-muted">AI team member</dt>
                      <dd className="font-mono text-[12px]">{request.requester_ref}</dd>
                    </>
                  ) : null}
                  <dt className="text-fg-muted">Asked</dt>
                  <dd>{when(a.created_at)}</dd>
                  <dt className="text-fg-muted">Who may decide</dt>
                  <dd className="font-mono text-[12px]">{a.required_permission}</dd>
                  <dt className="text-fg-muted">Content fingerprint</dt>
                  <dd className="font-mono text-[12px] break-all">{a.payload_hash}</dd>
                </dl>
              </Disclosure>
              {a.status === "pending" && !canDecide ? (
                <p className="text-[13px] text-fg-muted">Owners, admins and approvers decide these.</p>
              ) : null}
              {a.status === "pending" && canDecide ? (
                <div className="grid gap-3 sm:grid-cols-2">
                  <ActionForm
                    action={decideApproval.bind(null, org, brand, a.id, "approve")}
                    submitLabel="Approve"
                    className="flex flex-col gap-2"
                  >
                    <Field id={`approve-${a.id}`} label="Comment (optional)">
                      <Input id={`approve-${a.id}`} name="comment" maxLength={1000} />
                    </Field>
                  </ActionForm>
                  <ActionForm
                    action={decideApproval.bind(null, org, brand, a.id, "reject")}
                    submitLabel="Reject"
                    variant="secondary"
                    className="flex flex-col gap-2"
                  >
                    <Field id={`reject-${a.id}`} label="Reason" hint="The AI and the team see why.">
                      <Input id={`reject-${a.id}`} name="comment" maxLength={1000} required />
                    </Field>
                  </ActionForm>
                </div>
              ) : null}
            </Card>
          );
        })}
      </div>
    </>
  );
}
