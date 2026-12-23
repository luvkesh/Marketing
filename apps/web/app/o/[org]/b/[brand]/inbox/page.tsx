import { randomUUID } from "node:crypto";

import { Badge, Card, Disclosure, EmptyState, Field, PageHeader, Textarea } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { ChannelLogo } from "@/components/channel-logo";
import { LongText } from "@/components/long-text";
import { api, data } from "@/lib/api";
import {
  KIND_FILTERS,
  KIND_LABEL,
  bodyAfterTitle,
  canReplyNow,
  channelName,
  inboxHref,
  isNotSent,
  kindCount,
  kindFilter,
  lastNotSent,
  logoKey,
  needsPersonCount,
  ownPage,
  personReason,
  progressLabel,
  replyLimit,
  summary,
  urgencyLabel,
} from "@/lib/inbox";
import { inZone } from "@/lib/publishing";
import { stars } from "@/lib/reviews";
import { zoneLabel } from "@/lib/when";
import { can, rightsIn } from "@/lib/roles";

import { dismissFromInbox, escalateFromInbox, replyFromInbox } from "./actions";

type Item = components["schemas"]["InboxItemOut"];
type NotSent = { text: string; reason: string | null };

/** One inbox (Reach idea 6): everything that waits for the brand, most urgent first. Replies
 * and decisions use each item's own routes, so the Action Gateway still sends every reply. */
export default async function Inbox({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ kind?: string; urgency?: string }>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const kind = kindFilter(search.kind);
  const needsPerson = search.urgency === "needs_person";
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/inbox`);
  const path = { org_id: org, brand_id: brand };
  const [brandRow, me, inbox] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inbox", {
        params: { path, query: { kind: kind || undefined, urgency: needsPerson ? "needs_person" : undefined } },
      })
      .then(data),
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
        description={`Comments, WhatsApp messages, reviews and community threads that wait for you, in one place, most urgent first. Times are in ${zoneLabel(zone)}.`}
      />
      <Disclosure label="How the inbox is sorted" openLabel="Hide how the inbox is sorted" className="mb-4">
        <p className="max-w-2xl text-[13px] text-fg-muted">
          Needs a person comes first: a comment that names a legal, press, safety or refund topic, one a teammate sent to a
          person, or a review that names one. Then complaints, then questions, then the rest, newest first. A reply you
          send here goes out as you, once your rules allow it, just as from Reviews or Comments & messages. Something you
          set aside leaves the inbox; bring it back from its own page.
        </p>
      </Disclosure>
      <p className="mb-3 text-[15px] font-medium" data-testid="inbox-summary">
        {summary(counts, Boolean(kind) || needsPerson)}
      </p>
      <nav aria-label="Filter the inbox" className="mb-4 flex flex-wrap items-center gap-2 text-[13px]">
        {KIND_FILTERS.map((f) => {
          // Each chip counts within the other filter, so its number matches the list it opens.
          const n = kindCount(counts, f.value, needsPerson);
          const label = n ? `${f.label} (${n})` : f.label;
          return f.value === kind ? (
            <span key={f.value} aria-current="page" className="rounded-full border border-accent px-3 py-1 font-medium">
              {label}
            </span>
          ) : (
            <Link
              key={f.value}
              className="rounded-full border border-border px-3 py-1 hover:bg-surface-muted"
              href={inboxHref(base, f.value, needsPerson)}
            >
              {label}
            </Link>
          );
        })}
        <Link
          className={
            needsPerson
              ? "rounded-full border border-danger px-3 py-1 font-medium text-danger"
              : "rounded-full border border-border px-3 py-1 hover:bg-surface-muted"
          }
          aria-current={needsPerson ? "page" : undefined}
          href={inboxHref(base, kind, !needsPerson)}
        >
          {needsPerson ? "Showing only what needs a person" : `Only what needs a person (${needsPersonCount(counts, kind)})`}
        </Link>
      </nav>
      {inbox.items.length === 0 ? (
        <Card>
          <EmptyState title={kind || needsPerson ? "Nothing here" : "All caught up"}>
            {kind || needsPerson
              ? "Nothing of this kind waits for you."
              : "New comments, WhatsApp messages, reviews and community threads arrive here each time their accounts sync."}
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
              notSentReply={failed.get(i.id) ?? null}
            />
          ))}
        </ul>
      )}
      {inbox.more ? (
        <p className="mt-3 text-[13px] text-fg-muted">
          More are waiting than this page shows: answer or set some aside, or open each kind&apos;s own page.
        </p>
      ) : null}
    </>
  );
}

function InboxItem({
  i,
  org,
  brand,
  base,
  zone,
  canAct,
  windowOpen,
  notSentReply,
}: {
  i: Item;
  org: string;
  brand: string;
  base: string;
  zone: string;
  canAct: boolean;
  windowOpen: boolean;
  notSentReply: NotSent | null;
}) {
  // A reply that was not sent ("failed") can be written again.
  const notSent = isNotSent(i.progress);
  const canReply = canAct && windowOpen && (i.progress === "none" || notSent);
  const urgency = urgencyLabel(i.urgency);
  const progress = progressLabel(i.progress);
  const page = ownPage(base, i.kind);
  const limit = replyLimit(i.kind, i.channel);
  const body = bodyAfterTitle(i.title, i.text);
  const why = personReason(i.urgency, i.why);
  const draft = notSentReply?.text ?? i.suggested_reply ?? "";
  return (
    <li>
      <Card className="flex flex-col gap-2" data-testid="inbox-item" data-kind={i.kind}>
        <div className="flex flex-wrap items-center gap-2 text-[13px]">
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
          <span aria-label={`${i.rating} of 5 stars`} className="text-[13px] text-warning">
            {stars(i.rating)}
          </span>
        ) : null}
        {i.title ? <p className="font-medium">{i.title}</p> : null}
        {body ? <LongText text={body} /> : null}
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-fg-muted">
          {why ? <span>Why a person: {why}</span> : null}
          {i.kind === "message" && !windowOpen ? (
            <span>The 24-hour WhatsApp reply window is closed or there is no number: answer in WhatsApp itself.</span>
          ) : null}
          {i.kind === "message" && windowOpen && i.window_closes_at ? (
            <span>You can reply on WhatsApp until {inZone(i.window_closes_at, zone)}.</span>
          ) : null}
          {notSent ? (
            <span className="wrap-anywhere">
              {notSentReply?.reason
                ? `Your last reply was not sent. ${notSentReply.reason.replace(/\.?$/, ".")} It is back in the box: change it or send it again.`
                : "Your last reply was not sent: see why on its own page, or write it again."}
            </span>
          ) : null}
          {i.url ? (
            <a className="text-accent hover:underline" href={i.url} target="_blank" rel="noreferrer">
              Open the thread
            </a>
          ) : null}
          <Link className="text-accent hover:underline" href={page.href}>
            {i.kind === "thread" ? "Draft a reply in Community threads" : page.label}
          </Link>
        </div>
        {canReply ? (
          <Disclosure
            label="Write a reply"
            openLabel="Hide the reply"
            defaultOpen={Boolean(draft)}
            keepMounted
          >
            <ActionForm
              action={replyFromInbox.bind(null, org, brand, i.kind, i.id, randomUUID())}
              submitLabel="Send reply"
              resetOnSuccess
              className="mt-2"
            >
              <Field
                id={`reply-${i.id}`}
                label="Reply"
                hint={
                  i.urgency === "needs_person"
                    ? "This was sent to a person: you are that person. Check what you promise."
                    : notSentReply
                      ? "Your reply that was not sent. Change it if you need to: it goes out as you, once your rules allow it."
                      : i.suggested_reply
                        ? "Drafted by your AI team. Edit it before you send: it goes out as you, once your rules allow it."
                        : "Sent as you, once your rules allow it."
                }
              >
                <Textarea
                  id={`reply-${i.id}`}
                  name="text"
                  rows={draft ? 3 : 2}
                  defaultValue={draft}
                  maxLength={limit}
                  required
                />
              </Field>
            </ActionForm>
          </Disclosure>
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
