import { Badge, Card, EmptyState, Field, Input, InlineAlert, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import {
  CATEGORY_LABEL,
  COMMUNITY_ROLES,
  FILTERS,
  OPEN_TRIAGE,
  WHATSAPP_MAX_REPLY,
  type ReplyWindow,
  categoryText,
  commentStatus,
  replyWindow,
  repliesByComment,
  replyStatus,
  triageText,
} from "@/lib/community";
import { inZone } from "@/lib/publishing";

import { askForTriage, decideComment, replyToComment } from "./actions";

type Comment = components["schemas"]["CommentOut"];
type Reply = components["schemas"]["ReplyOut"];
type Status = Comment["status"];

/** The community inbox (backlog 5.6.1): comments on the brand's posts and messages to its
 * WhatsApp number (6.6.3), read by each account's sync. Replies go out only through the
 * Action Gateway, from the reply workflow. */
export default async function Community({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ status?: string }>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const filter = FILTERS.find((f) => f.value === search.status)?.value ?? "";
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/community`);
  const path = { org_id: org, brand_id: brand };
  const status = (filter || undefined) as Status | undefined;
  const [brandRow, me, comments, waiting, accounts, publications, replies, triages] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/comments", { params: { path, query: { status } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/comments/waiting", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publishing/accounts", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/replies", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/comment-triages", { params: { path } }).then(data),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canDecide = COMMUNITY_ROLES.includes(role);
  const accountName = new Map(accounts.map((a) => [a.account_id, a.display_name]));
  const adaptationOf = new Map(publications.map((p) => [p.id, p.adaptation_id]));
  const answers = repliesByComment(replies);
  const zone = brandRow.timezone;
  const latest = triages[0];
  const latestText = latest ? triageText(latest) : null;
  const asking = latest !== undefined && OPEN_TRIAGE.has(latest.status);
  const now = new Date().getTime();
  return (
    <>
      <PageHeader
        title="Comments & messages"
        description={`Comments people left on the brand's posts and messages customers sent its WhatsApp number, read with each sync of the connected accounts. A comment that names a legal, press, safety or refund topic goes to a person as it arrives; a WhatsApp STOP opts the number out of marketing by itself. Replies are written by people and go out through the Action Gateway as the person who wrote them. Times are in ${zone}.`}
      />
      <nav aria-label="Filter comments" className="mb-4 flex flex-wrap gap-2 text-[13px]">
        {FILTERS.map((f) => {
          const count = f.value === "escalated" ? waiting.escalated : f.value === "new" ? waiting.new : null;
          const label = count ? `${f.label} (${count})` : f.label;
          return f.value === filter ? (
            <span key={f.value} aria-current="page" className="rounded border border-accent px-2 py-1 font-medium">
              {label}
            </span>
          ) : (
            <Link
              key={f.value}
              className="rounded border border-border px-2 py-1 hover:bg-surface-muted"
              href={f.value ? `${base}/community?status=${f.value}` : `${base}/community`}
            >
              {label}
            </Link>
          );
        })}
      </nav>
      <Card className="mb-4 flex flex-col gap-2" data-testid="triage">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">Community manager</span>
          <Badge tone="accent">AI suggestions</Badge>
        </div>
        <p className="text-[13px] text-fg-muted">
          An agent reads the new comments nobody has sorted, suggests a category for each and drafts a reply in the
          brand&apos;s voice. It never sends anything: you edit a suggested reply and send it yourself. Comments a rule
          sent to a person are never given to it, and it can send more to a person.
        </p>
        {latestText ? (
          <InlineAlert tone={latestText.tone} title={latestText.text}>
            {latest?.data_realm === "demo" ? "Demo data: the comments came from simulated accounts." : null}
          </InlineAlert>
        ) : null}
        {canDecide && !asking ? (
          <ActionForm action={askForTriage.bind(null, org, brand)} submitLabel="Suggest categories and replies" />
        ) : null}
      </Card>
      {comments.length === 0 ? (
        <Card>
          <EmptyState title={filter ? "No comments here" : "No comments yet"}>
            Comments on the brand&apos;s published posts arrive with each sync of the account they were posted to.
          </EmptyState>
        </Card>
      ) : (
        <ul className="flex flex-col gap-3" data-testid="comments">
          {comments.map((c) => (
            <CommentItem
              key={c.id}
              c={c}
              org={org}
              brand={brand}
              zone={zone}
              account={accountName.get(c.integration_account_id) ?? "A disconnected account"}
              adaptation={c.publication_id ? adaptationOf.get(c.publication_id) : undefined}
              replies={answers.get(c.id) ?? []}
              canDecide={canDecide}
              window={replyWindow(c, now)}
            />
          ))}
        </ul>
      )}
    </>
  );
}

function CommentItem({
  c,
  org,
  brand,
  zone,
  account,
  adaptation,
  replies,
  canDecide,
  window,
}: {
  c: Comment;
  org: string;
  brand: string;
  zone: string;
  account: string;
  adaptation: string | undefined;
  replies: Reply[];
  canDecide: boolean;
  window: ReplyWindow | null;
}) {
  const status = commentStatus(c.status);
  const category = categoryText(c);
  const decide = (to: Status) => decideComment.bind(null, org, brand, c.id, to);
  // The agent's draft fills the reply box until someone has replied.
  const suggested = replies.length === 0 ? c.suggested_reply : null;
  const canReply = canDecide && (window === null || window.kind === "open");
  return (
    <li>
      <Card className="flex flex-col gap-2" data-testid="comment">
        <div className="flex flex-wrap items-center gap-2 text-[13px]">
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="font-medium">{c.author_name}</span>
          <span className="text-fg-muted">
            on {account} · {inZone(c.commented_at, zone)}
          </span>
          {c.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
        </div>
        <p className="whitespace-pre-wrap">{c.text}</p>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-fg-muted">
          {category ? <span>Category: {category}</span> : <span>Not categorized yet</span>}
          {c.escalated_because ? <span data-testid="escalated-because">Why a person: {c.escalated_because}</span> : null}
          {window !== null ? (
            c.contact_id ? (
              <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/contacts/${c.contact_id}`}>
                WhatsApp message: the contact
              </Link>
            ) : (
              <span>WhatsApp message</span>
            )
          ) : adaptation ? (
            <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/studio/adaptations/${adaptation}`}>
              The post in the Studio
            </Link>
          ) : (
            <span>On a post not published from here</span>
          )}
          {c.note ? <span>Note: {c.note}</span> : null}
        </div>
        {c.suggestion_note ? (
          <p className="text-[13px] text-fg-muted" data-testid="suggestion-note">
            Agent&apos;s note ({c.suggestion_confidence ?? "unknown"} confidence): {c.suggestion_note}
          </p>
        ) : null}
        {replies.length ? (
          <ul className="flex flex-col gap-2 border-l-2 border-border pl-3" aria-label="Replies">
            {replies.map((r) => {
              const status = replyStatus(r.status);
              return (
                <li key={r.id} className="flex flex-col gap-1 text-[13px]" data-testid="reply">
                  <span className="flex flex-wrap items-center gap-2">
                    <Badge tone={status.tone}>{status.label}</Badge>
                    <span className="text-fg-muted">{inZone(r.verified_at ?? r.created_at, zone)}</span>
                    {r.url ? (
                      <a className="text-accent hover:underline" href={r.url} target="_blank" rel="noreferrer">
                        Open the reply
                      </a>
                    ) : null}
                  </span>
                  <span className="whitespace-pre-wrap">{r.text}</span>
                  {r.reason ? <span className="text-fg-muted">{r.reason}</span> : null}
                </li>
              );
            })}
          </ul>
        ) : null}
        {window !== null && c.status !== "handled" && c.status !== "dismissed" ? (
          <p className="text-[13px] text-fg-muted" data-testid="reply-window">
            {windowText(window, zone)}
          </p>
        ) : null}
        {canReply ? (
          <ActionForm action={replyToComment.bind(null, org, brand, c.id)} submitLabel="Send reply" resetOnSuccess>
            <Field
              id={`reply-${c.id}`}
              label="Reply"
              hint={
                c.status === "escalated"
                  ? "This comment was sent to a person: you are that person. Check what you promise."
                  : suggested
                    ? "Drafted by the community manager (AI). Edit it before you send: it goes out as you, through the Action Gateway."
                    : window !== null
                      ? "Sent as you to the customer's WhatsApp, through the Action Gateway (at most 4,096 characters)."
                      : "Sent as you, through the Action Gateway."
              }
            >
              <Textarea
                id={`reply-${c.id}`}
                name="text"
                rows={suggested ? 3 : 2}
                defaultValue={suggested ?? ""}
                maxLength={window !== null ? WHATSAPP_MAX_REPLY : undefined}
                required
              />
            </Field>
          </ActionForm>
        ) : null}
        {canDecide ? (
          <div className="flex flex-wrap items-end gap-3 border-t border-border pt-2">
            {c.status !== "handled" ? (
              <ActionForm action={decide("handled")} submitLabel="Mark handled" className="flex flex-wrap items-end gap-2">
                <Field id={`category-${c.id}`} label="Category">
                  <Select id={`category-${c.id}`} name="category" defaultValue={c.category ?? ""}>
                    <option value="">Leave as it is</option>
                    {Object.entries(CATEGORY_LABEL).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id={`note-${c.id}`} label="Note (optional)">
                  <Input id={`note-${c.id}`} name="note" maxLength={1000} />
                </Field>
              </ActionForm>
            ) : null}
            {c.status !== "dismissed" ? (
              <ActionForm action={decide("dismissed")} submitLabel="Dismiss" variant="secondary" />
            ) : null}
            {c.status !== "escalated" ? (
              <ActionForm action={decide("escalated")} submitLabel="Send to a person" variant="secondary" />
            ) : null}
            {c.status === "handled" || c.status === "dismissed" ? (
              <ActionForm action={decide("new")} submitLabel="Back to new" variant="secondary" />
            ) : null}
          </div>
        ) : null}
      </Card>
    </li>
  );
}

function windowText(window: ReplyWindow, zone: string): string {
  if (window.kind === "open") return `You can reply on WhatsApp until ${inZone(window.closes, zone)}.`;
  if (window.kind === "no_number") {
    return "Meta shares no phone number for this customer, so the reply cannot go from here: answer them in WhatsApp itself.";
  }
  const when = window.closes ? ` at ${inZone(window.closes, zone)}` : "";
  return `The 24-hour window closed${when}: WhatsApp takes only an approved template now, so answer with a broadcast or wait for the customer to write again.`;
}
