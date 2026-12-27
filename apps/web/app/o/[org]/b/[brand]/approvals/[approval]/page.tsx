import { Badge, Card, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { SelfApproveForm, WithdrawForm } from "@/components/self-approve-form";
import { api, data, ownRoles } from "@/lib/api";
import {
  askedBy as askedByLabel,
  closedLabel,
  closedMessage,
  closedText,
  commentLabel,
  isDemoRequest,
  requestLink,
  contentEntries,
  uniqueEntries,
  outcomeLink,
  outcomeWithPublication,
  ownRequest,
  OWN_REQUEST_NOTE,
  SELF_APPROVED_LABEL,
  reasonText,
  requestPlace,
  requestSummary,
  approvalTabTitle,
  STATUS_LABEL,
  statusBadge,
  contentHeading,
  timeLeft,
  whoMayDecide,
  withdrawn,
  withoutPlace,
} from "@/lib/approvals";
import { brandTimeZone } from "@/lib/brand-time";
import { formatMinor } from "@/lib/money";
import { actionName } from "@/lib/names";
import { adRequestEntries } from "@/lib/ad-approvals";
import { platformLabel } from "@/lib/integrations";
import { dateTime } from "@/lib/when";
import { can, rightsIn, roleIn } from "@/lib/roles";

import { decideApproval } from "../actions";

/**
 * One request on one page, made to fit a phone: where a link in the daily digest lands
 * after sign-in. The link itself decides nothing; the buttons here are the same decision
 * as on the Approvals page.
 */
/** The tab names the request, so two requests opened from a digest can be told apart (t4-10). */
export async function generateMetadata({
  params,
}: {
  params: Promise<{ org: string; brand: string; approval: string }>;
}): Promise<Metadata> {
  const { org, brand, approval } = await params;
  const here = `/o/${org}/b/${brand}/approvals/${approval}`;
  try {
    const { data: found } = await (await api(here)).GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals/{approval_id}", {
      params: { path: { org_id: org, brand_id: brand, approval_id: approval } },
    });
    return { title: found ? approvalTabTitle(actionName(found.action_request.action_type)) : "Approval" };
  } catch {
    return { title: "Approval" };
  }
}

export default async function ApprovalRequest({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; approval: string }>;
  searchParams: Promise<{ closed?: string | string[] }>;
}) {
  const { org, brand, approval } = await params;
  const closed = closedMessage((await searchParams).closed, "request");
  const list = `/o/${org}/b/${brand}/approvals`;
  const here = `${list}/${approval}`;
  const client = await api(here);
  const [timeZone, me, a, members, accounts, publications, roles] = await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/me").then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals/{approval_id}", {
        params: { path: { org_id: org, brand_id: brand, approval_id: approval } },
      })
      .then((r) => data(r, here)),
    // Only to name the person who asked: if the team cannot be read, it says "A person".
    client
      .GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: org } } })
      .then((r) => r.data ?? [])
      .catch(() => []),
    // Only to name the account a post goes to and when: without them, the request says less.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", {
        params: { path: { org_id: org, brand_id: brand } },
      })
      .then((r) => r.data ?? [])
      .catch(() => []),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
        params: { path: { org_id: org, brand_id: brand } },
      })
      .then((r) => r.data ?? [])
      .catch(() => []),
    // "Who decides" names the business's own roles too.
    ownRoles(client, org),
  ]);
  const when = (iso: string) => dateTime(iso, timeZone);
  const rights = rightsIn(me, org);
  const canDecide = can(rights, "approvals.decide");
  const request = a.action_request;
  const label = actionName(request.action_type);
  const byPerson = request.requester_type !== "agent";
  const askedBy = askedByLabel(request, me.id, members);
  const pending = a.status === "pending";
  const outcome = a.outcome ? outcomeWithPublication(a.outcome, request.target_ref, publications, when, request.action_type) : null;
  const link = a.outcome ? outcomeLink(a.outcome) : null;
  const isAd = request.action_type.startsWith("ads.");
  const brandPath = { params: { path: { org_id: org, brand_id: brand } } };
  const [adAccountsList, adCampaign] = isAd
    ? await Promise.all([
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", brandPath)
          .then((r) => r.data ?? [])
          .catch(() => []),
        typeof request.target_ref.ad_campaign_id === "string"
          ? client
              .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}", {
                params: { path: { org_id: org, brand_id: brand, campaign_id: request.target_ref.ad_campaign_id } },
              })
              .then((r) => r.data ?? null)
              .catch(() => null)
          : Promise.resolve(null),
      ])
    : [[], null];
  const place = requestPlace(request.target_ref, accounts, publications, when, new Date());
  const content =
    adRequestEntries(
      request.action_type,
      request.payload,
      request.target_ref,
      new Map(adAccountsList.map((x) => [x.id, x])),
      platformLabel,
      adCampaign?.name,
    ) ?? uniqueEntries([
      ...place,
      ...contentEntries(request.payload, timeZone),
      ...contentEntries(withoutPlace(request.target_ref, place.length > 0), timeZone),
    ]);
  // The comment, message, review or broadcast it acts on.
  const opens = requestLink(`/o/${org}/b/${brand}`, request);

  return (
    <>
      <PageHeader
        title={label}
        description={requestSummary(a.status, byPerson, withdrawn(a), ownRequest(request, me.id))}
      />
      <div className="flex max-w-xl flex-col gap-3">
        {closed ? <InlineAlert tone="info" title={closed} /> : null}
        <Card role="region" aria-label={`${label} request`} className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={statusBadge(a).tone}>{statusBadge(a).label}</Badge>
            {a.status === "pending" ? (
              <span className="text-[0.8125rem] text-fg-muted">{timeLeft(a.expires_at, new Date())}</span>
            ) : null}
            {isDemoRequest(request) ? <Badge tone="warning">Demo data</Badge> : null}
            {opens ? (
              <Link className="text-[0.8125rem] text-accent hover:underline" href={opens.href}>
                {opens.label}
              </Link>
            ) : null}
          </div>
          <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[10rem_1fr]">
            <dt className="text-fg-muted">Asked by</dt>
            <dd>{askedBy}</dd>
            {request.estimated_cost_minor !== null && request.currency ? (
              <>
                <dt className="text-fg-muted">Estimated cost</dt>
                <dd>{formatMinor(request.estimated_cost_minor, request.currency)}</dd>
              </>
            ) : null}
            <dt className="text-fg-muted">{pending ? "Why it waits" : "Why it needed a yes"}</dt>
            <dd>
              <ul>
                {request.reasons.map((r) => (
                  <li key={`${r.step}-${r.code}`}>{reasonText(r)}</li>
                ))}
              </ul>
            </dd>
            {a.decided_at ? (
              <>
                <dt className="text-fg-muted">{closedLabel(a)}</dt>
                <dd className="flex flex-wrap items-center gap-2">
                  {closedText({ ...a, decided_at: a.decided_at }, when, me.id, members)}
                  {a.self_approved ? <Badge tone="info">{SELF_APPROVED_LABEL}</Badge> : null}
                </dd>
              </>
            ) : null}
            {a.outcome && outcome ? (
              <>
                <dt className="text-fg-muted">What happened</dt>
                <dd data-testid="approval-outcome" className="flex flex-wrap items-center gap-2">
                  <Badge tone={outcome.tone}>{outcome.label}</Badge>
                  <span>{outcome.text}</span>
                  {link ? (
                    <a className="text-accent hover:underline" href={link} rel="noreferrer" target="_blank">
                      Open it
                    </a>
                  ) : null}
                </dd>
              </>
            ) : null}
            {a.comment ? (
              <>
                <dt className="text-fg-muted">{commentLabel(a)}</dt>
                <dd>{a.comment}</dd>
              </>
            ) : null}
          </dl>
          {a.warning ? (
            <span data-testid="approval-warning">
              <InlineAlert tone="danger" title={a.warning} />
            </span>
          ) : null}
          {/* A heading and spacing, not a second box inside the card (owner rule). */}
          <section aria-label="Content to approve" className="border-t border-border/60 pt-4">
            <h2 className="mb-2 text-[0.8125rem] font-medium text-fg-muted">
              {pending && (!canDecide || (ownRequest(request, me.id) && !a.you_may_self_approve))
                ? "What it asks to do"
                : contentHeading(a.status)}
            </h2>
            {content.length === 0 ? <p className="text-[0.8125rem] text-fg-muted">There is no text to read: it points only at records.</p> : null}
            <dl className="flex flex-col gap-2 text-sm">
              {content.map(([k, v], i) => (
                <div key={`${k}-${i}`}>
                  <dt className="text-[0.75rem] font-medium text-fg-muted">{k}</dt>
                  <dd className="whitespace-pre-wrap break-words">{v}</dd>
                </div>
              ))}
            </dl>
          </section>
          {a.status !== "pending" ? (
            <InlineAlert tone="info" title={`This request is ${withdrawn(a) ? "withdrawn" : STATUS_LABEL[a.status].toLowerCase()}. There is nothing left to decide.`} />
          ) : ownRequest(request, me.id) && a.you_may_self_approve ? (
            <div className="flex flex-col gap-4">
              <SelfApproveForm
                action={decideApproval.bind(null, org, brand, a.id, "approve")}
                id="self-approve"
                drafted={!request.action_type.startsWith("content.")}
              >
                <input type="hidden" name="from" value="request" />
              </SelfApproveForm>
              <WithdrawForm action={decideApproval.bind(null, org, brand, a.id, "withdraw")} id="withdraw-comment">
                <input type="hidden" name="from" value="request" />
              </WithdrawForm>
            </div>
          ) : ownRequest(request, me.id) ? (
            // The asker may always withdraw, also without the right to decide others' requests.
            <div className="flex flex-col gap-3">
              <p className="text-[0.8125rem] text-fg-muted">{OWN_REQUEST_NOTE}</p>
              <WithdrawForm action={decideApproval.bind(null, org, brand, a.id, "withdraw")} id="withdraw-comment">
                <input type="hidden" name="from" value="request" />
              </WithdrawForm>
            </div>
          ) : !canDecide ? (
            <p className="text-[0.8125rem] text-fg-muted">
              {whoMayDecide(a.required_permission, { roles, reader: roleIn(me, org) })} decide this.
            </p>
          ) : (
            <div className="flex flex-col gap-4">
              <ActionForm
                action={decideApproval.bind(null, org, brand, a.id, "approve")}
                submitLabel="Approve"
                className="flex flex-col gap-2"
              >
                <input type="hidden" name="from" value="request" />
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
                <input type="hidden" name="from" value="request" />
                <Field id="reject-comment" label="Reason" hint="The AI and the team see why.">
                  <Input id="reject-comment" name="comment" maxLength={1000} required pattern=".*\S.*" title="Write why you are rejecting it." />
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
