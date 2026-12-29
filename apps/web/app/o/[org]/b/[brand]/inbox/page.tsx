import { randomUUID } from "node:crypto";

import { Badge, Card, Disclosure, EmptyState, PageHeader } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { ChannelLogo } from "@/components/channel-logo";
import { InboxReply } from "@/components/inbox-reply";
import { LongText } from "@/components/long-text";
import { api, data } from "@/lib/api";
import { CLOSED_WINDOW_ADVICE, NO_NUMBER_ADVICE, replyBlockedText } from "@/lib/community";
import {
  KIND_FILTERS,
  KIND_LABEL,
  PLATFORM_FILTERS,
  isMetaChat,
  metaWindow,
  PERSON_EXTRA_MS,
  platformFilter,
  bodyAfterTitle,
  canReplyNow,
  channelName,
  inboxHref,
  isNotSent,
  kindCount,
  kindFilter,
  lastNotSent,
  notSentText,
  logoKey,
  needsPersonCount,
  ownPage,
  personReason,
  progressLabel,
  replyLimit,
  summary,
  urgencyLabel,
  waitsForApproval,
  shownLine,
} from "@/lib/inbox";
import { count } from "@/lib/numbers";
import { inZone } from "@/lib/publishing";
import { stars } from "@/lib/reviews";
import { zoneLabel } from "@/lib/when";
import { can, rightsIn } from "@/lib/roles";

import { dismissFromInbox, escalateFromInbox, replyFromInbox } from "./actions";

type Item = components["schemas"]["InboxItemOut"];
type NotSent = { text: string; reason: string | null; requestedBy: string | null };

/** One inbox (Reach idea 6): everything that waits for the brand, most urgent first. Replies
 * and decisions use each item's own routes, so the Action Gateway still sends every reply. */
/** Items listed at once, most urgent first (speed hunt 3: 200, each with its reply form, was 2.7 MB). */
const INBOX_SHOWN = 50;

export default async function Inbox({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ kind?: string; urgency?: string; platform?: string }>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const kind = kindFilter(search.kind);
  const needsPerson = search.urgency === "needs_person";
  const platform = platformFilter(search.platform);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/inbox`);
  const path = { org_id: org, brand_id: brand };
  const [brandRow, me, inbox, reads] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inbox", {
        params: {
          path,
          query: {
            kind: kind || undefined,
            urgency: needsPerson ? "needs_person" : undefined,
            platform: platform || undefined,
            limit: INBOX_SHOWN,
          },
        },
      })
      .then(data),
    // Accounts whose comments or private messages can't be read, and why (soft: the list
    // still shows without it).
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inbox/reads", { params: { path } })
      .then((r) => (r.data ?? []).filter((x) => x.status === "cant_read")),
  ]);
  const rights = rightsIn(me, org);
  const canAct = can(rights, "actions.execute");
  const zone = brandRow.timezone;
  const now = new Date().getTime();
  const counts = inbox.counts;
  // A refused comment or message reply: read its reason and words, so the item says why and
  // the box opens with them. Only the few items whose newest reply failed are read.
  const failed = new Map<string, NotSent>(
    await Promise.all(
      inbox.items
        .filter((i) => (i.kind === "comment" || i.kind === "message") && isNotSent(i.progress))
        .map(async (i): Promise<[string, NotSent | null]> => {
          const { data: rows } = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/replies", {
            params: { path, query: { comment_id: i.id } },
          });
          return [i.id, lastNotSent(rows ?? [])];
        }),
    ).then((pairs) => pairs.filter((p): p is [string, NotSent] => p[1] !== null)),
  );
  return (
    <>
      <PageHeader
        title="Inbox"
        description={`Comments, private messages (WhatsApp, Instagram, Messenger), reviews and community threads that wait for you, in one place, most urgent first. Times are in ${zoneLabel(zone)}.`}
      />
      {reads.length ? <CantRead reads={reads} /> : null}
      <Disclosure label="How the inbox is sorted" openLabel="Hide how the inbox is sorted" className="mb-4">
        <p className="max-w-2xl text-[0.8125rem] text-fg-muted">
          Needs a person comes first: a comment that names a legal, press, safety or refund topic, one a teammate sent to a
          person, or a review that names one. Then complaints, then questions, then the rest, newest first. A reply you
          send here goes out as you, once your rules allow it, just as from Reviews or Comments & messages. Something you
          set aside leaves the inbox; bring it back from its own page.
        </p>
      </Disclosure>
      <p className="mb-3 text-[0.9375rem] font-medium" data-testid="inbox-summary">
        {summary(counts, Boolean(kind) || needsPerson || Boolean(platform))}
      </p>
      <nav aria-label="Filter the inbox" className="mos-chips mb-4 items-center">
        {KIND_FILTERS.map((f) => {
          // Each chip counts within the other filter, so its number matches the list it opens.
          const n = kindCount(counts, f.value, needsPerson);
          const label = n ? `${f.label} (${count(n)})` : f.label;
          return f.value === kind ? (
            <span key={f.value} aria-current="page" className="mos-chip">
              {label}
            </span>
          ) : (
            <Link
              key={f.value}
              className="mos-chip"
              href={inboxHref(base, f.value, needsPerson, platform)}
            >
              {label}
            </Link>
          );
        })}
        <Link
          className="mos-chip"
          aria-current={needsPerson ? "page" : undefined}
          href={inboxHref(base, kind, !needsPerson, platform)}
        >
          {needsPerson ? "Showing only what needs a person" : `Only what needs a person (${count(needsPersonCount(counts, kind))})`}
        </Link>
      </nav>
      <nav aria-label="Filter by platform" className="mos-chips mb-4 items-center" data-testid="inbox-platforms">
        {PLATFORM_FILTERS.map((f) =>
          f.value === platform ? (
            <span key={f.value} aria-current="page" className="mos-chip">
              {f.value ? <ChannelLogo channel={f.value} size={14} /> : null}
              {f.label}
            </span>
          ) : (
            <Link key={f.value} className="mos-chip" href={inboxHref(base, kind, needsPerson, f.value)}>
              {f.value ? <ChannelLogo channel={f.value} size={14} /> : null}
              {f.label}
            </Link>
          ),
        )}
      </nav>
      {inbox.items.length === 0 ? (
        <Card>
          <EmptyState title={kind || needsPerson || platform ? "Nothing here" : "All caught up"}>
            {kind || needsPerson || platform
              ? "Nothing of this kind waits for you."
              : "New comments, private messages, reviews and community threads arrive here as their accounts are read."}
          </EmptyState>
        </Card>
      ) : (
        <ul className="flex flex-col gap-3" data-testid="inbox">
          {inbox.items.map((i) => (
            <InboxItem
              key={`${i.kind}-${i.id}`}
              i={i}
              org={org}
              brand={brand}
              base={base}
              zone={zone}
              canAct={canAct}
              windowOpen={canReplyNow(i, now)}
              now={now}
              notSentReply={failed.get(i.id) ?? null}
              meId={me.id}
            />
          ))}
        </ul>
      )}
      {inbox.more ? (
        <p className="mt-3 text-[0.8125rem] text-fg-muted" data-testid="inbox-more">
          {shownLine(counts, kind, needsPerson, inbox.items.length)} More are waiting than this page shows: answer or set
          some aside, or open each kind&apos;s own page.
        </p>
      ) : null}
    </>
  );
}

/** Meta's windows for an Instagram or Messenger chat, in plain words. */
function chatWindowText(closesAt: string | null | undefined, now: number, zone: string): string {
  const state = metaWindow(closesAt, now);
  if (state === "open" && closesAt) return `Meta allows an answer until ${inZone(closesAt, zone)}.`;
  if (state === "person" && closesAt) {
    const last = new Date(Date.parse(closesAt) + PERSON_EXTRA_MS).toISOString();
    return `Meta's 24-hour window has closed. A teammate can still answer until ${inZone(last, zone)}; automatic replies cannot.`;
  }
  return "Meta no longer allows an answer to this chat: it is more than 7 days since the customer wrote.";
}

function InboxItem({
  i,
  org,
  brand,
  base,
  zone,
  canAct,
  windowOpen,
  now,
  notSentReply,
  meId,
}: {
  i: Item;
  org: string;
  brand: string;
  base: string;
  zone: string;
  canAct: boolean;
  windowOpen: boolean;
  now: number;
  notSentReply: NotSent | null;
  meId: string;
}) {
  // A reply that was not sent ("failed") can be written again.
  const notSent = isNotSent(i.progress);
  const blocked = replyBlockedText(i.reply_blocked);
  const answered = i.progress === "answered";
  const canReply = canAct && windowOpen && blocked === null && (i.progress === "none" || notSent || answered);
  const urgency = urgencyLabel(i.urgency);
  const progress = progressLabel(i.progress);
  const page = ownPage(base, i.kind, i.id, i.status);
  const limit = replyLimit(i.kind, i.channel);
  const body = bodyAfterTitle(i.title, i.text);
  const why = personReason(i.urgency, i.why);
  const draft = notSentReply?.text ?? i.suggested_reply ?? "";
  const metaChat = isMetaChat(i.channel);
  return (
    <li>
      <Card className="flex flex-col gap-2" data-testid="inbox-item" data-kind={i.kind}>
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <ChannelLogo channel={logoKey(i.channel)} size={18} />
          <span className="font-medium">{channelName(i.channel)}</span>
          <span className="text-fg-muted">
            {KIND_LABEL[i.kind]} · {i.author} · {inZone(i.at, zone)}
          </span>
          <Badge tone={urgency.tone}>{urgency.label}</Badge>
          {progress ? <Badge tone={progress.tone}>{progress.label}</Badge> : null}
          {i.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        {i.rating ? (
          <span aria-label={`${i.rating} of 5 stars`} className="text-[0.8125rem] text-warning">
            {stars(i.rating)}
          </span>
        ) : null}
        {i.title ? <p className="font-medium">{i.title}</p> : null}
        {body ? <LongText text={body} /> : null}
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[0.8125rem] text-fg-muted">
          {why ? <span>Why a person: {why}</span> : null}
          {blocked !== null ? (
            <span>{blocked}</span>
          ) : metaChat ? (
            <span data-testid="inbox-chat-window">{chatWindowText(i.window_closes_at, now, zone)}</span>
          ) : i.kind === "message" && !windowOpen ? (
            <span>
              {i.contact_id
                ? `The 24-hour reply window has closed. ${CLOSED_WINDOW_ADVICE}`
                : NO_NUMBER_ADVICE}
            </span>
          ) : null}
          {waitsForApproval(i.progress) ? (
            <span>
              Your reply waits for a yes in{" "}
              <Link className="text-accent hover:underline" href={`${base}/approvals`}>
                Approvals
              </Link>
              .
            </span>
          ) : null}
          {answered ? (
            <span>
              A reply already went out{i.answered_at ? ` on ${inZone(i.answered_at, zone)}` : ""}: check it before you
              answer again.
            </span>
          ) : null}
          {i.kind === "message" && windowOpen && i.window_closes_at && blocked === null ? (
            <span>You can reply on WhatsApp until {inZone(i.window_closes_at, zone)}.</span>
          ) : null}
          {notSent ? (
            <span className="wrap-anywhere">
              {notSentText(notSentReply, meId, blocked !== null)}
            </span>
          ) : null}
          {i.url ? (
            <a className="text-accent hover:underline" href={i.url} target="_blank" rel="noreferrer">
              Open the thread
            </a>
          ) : null}
          {metaChat ? (
            <Link className="text-accent hover:underline" href={`${base}/inbox/chats/${i.id}`}>
              Open the chat
            </Link>
          ) : null}
          <Link className="text-accent hover:underline" href={page.href}>
            {i.kind === "thread" ? "Draft a reply in Community threads" : page.label}
          </Link>
          {i.kind === "message" && i.contact_id ? (
            <Link className="text-accent hover:underline" href={`${base}/contacts/${i.contact_id}`}>
              Open {i.author}&apos;s contact
            </Link>
          ) : null}
        </div>
        {canAct ? (
          <InboxReply
            action={replyFromInbox.bind(null, org, brand, i.kind, i.id, randomUUID())}
            canReply={canReply}
            fieldId={`reply-${i.id}`}
            draft={draft}
            limit={limit}
            hint={
              i.urgency === "needs_person"
                ? "This was sent to a person: you are that person. Check what you promise."
                : notSentReply
                  ? "Your reply that was not sent. Change it if you need to: it goes out as you, once your rules allow it."
                  : i.suggested_reply
                    ? "Drafted by your AI team. Edit it before you send: it goes out as you, once your rules allow it."
                    : "Sent as you, once your rules allow it."
            }
          />
        ) : null}
        {canAct ? (
          <div className="flex flex-wrap items-center gap-2">
            <ActionForm
              action={dismissFromInbox.bind(null, org, brand, i.kind, i.id)}
              submitLabel="Set aside"
              variant="secondary"
            />
            {(i.kind === "comment" || i.kind === "message") && i.urgency !== "needs_person" ? (
              <ActionForm action={escalateFromInbox.bind(null, org, brand, i.id)} submitLabel="Send to a person" variant="secondary" />
            ) : null}
          </div>
        ) : null}
      </Card>
    </li>
  );
}

type Read = components["schemas"]["InboxReadOut"];

const READ_WHAT: Readonly<Record<Read["resource"], string>> = {
  post_comments: "comments",
  messages: "private messages",
};

/** Accounts whose comments or private messages can't be read, and why. */
function CantRead({ reads }: { reads: Read[] }) {
  return (
    <Card className="mb-4 flex flex-col gap-2" data-testid="inbox-cant-read">
      <p className="font-medium">Some messages can&apos;t be read yet</p>
      <ul className="flex flex-col gap-1.5 text-[0.8125rem]">
        {reads.map((r) => (
          <li key={`${r.integration_account_id}-${r.resource}`} className="flex flex-wrap items-center gap-2">
            <ChannelLogo channel={logoKey(r.channel)} size={16} />
            <span className="font-medium">
              {r.display_name}: {READ_WHAT[r.resource]}
            </span>
            <span className="text-fg-muted wrap-anywhere">{r.reason}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
