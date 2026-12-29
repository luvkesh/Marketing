import { randomUUID } from "node:crypto";

import { Badge, Card, Disclosure, EmptyState, Field, Input, InlineAlert, PageHeader, Select, Textarea, Term } from "@mos/ui";
import { HashHighlight } from "@/components/hash-highlight";
import { Timer } from "lucide-react";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import { FirstHelloToday, replyTime } from "@/components/first-hello-today";
import { channelBrand } from "@/lib/channel-brands";
import { PageLinks } from "@/components/page-links";
import { api, data } from "@/lib/api";
import { GLOSSARY } from "@/lib/glossary";
import {
  CATEGORY_LABEL,
  FILTERS,
  OPEN_TRIAGE,
  CLOSED_WINDOW_ADVICE,
  NO_NUMBER_ADVICE,
  type ReplyWindow,
  answersByComment,
  assistantDraft,
  assistantLine,
  assistantSummary,
  categoryText,
  commentReplyLimit,
  commentStatus,
  escalationReason,
  firstHelloByComment,
  firstHelloLine,
  firstHelloSummary,
  replyBlockedText,
  replyWindow,
  repliesByComment,
  replyStatus,
  triageText,
  COMMENT_KINDS,
  commentKind,
  communityHref,
  SWITCH_LABEL,
  switchState,
} from "@/lib/community";
import { PLATFORM_FILTERS, platformFilter } from "@/lib/inbox";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { inZone } from "@/lib/publishing";
import { zoneLabel } from "@/lib/when";
import { can, rightsIn } from "@/lib/roles";

import {
  askForTriage,
  decideComment,
  nameAssistant,
  replyToComment,
  setFirstHello,
  setFirstHelloSwitch,
  setSalesAssistant,
} from "./actions";

type Comment = components["schemas"]["CommentOut"];
type Reply = components["schemas"]["ReplyOut"];
type AssistantAnswer = components["schemas"]["SalesAssistantAnswerOut"];
type FirstHelloAnswer = components["schemas"]["FirstHelloAnswerOut"];
type Status = Comment["status"];

/** Comments on one page (speed hunt 3: 200 at once, each with its forms, was 2.8 MB). */
const COMMENTS_PER_PAGE = 50;

/** The community inbox (backlog 5.6.1): comments on the brand's posts and messages to its
 * WhatsApp number (6.6.3), read by each account's sync. Replies go out only through the
 * Action Gateway, from the reply workflow. */
/** First Hello's outcome for a comment, as a short tag in the panel's latest rows. */
const HELLO_TAG = { replied: "Replied", suggested: "Suggested", handed_off: "Left to you", skipped: "Needed nothing" } as const;
const HELLO_TONE = { replied: "good", suggested: undefined, handed_off: "warning", skipped: undefined } as const;

export default async function Community({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ status?: string; kind?: string; platform?: string; page?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const filter = FILTERS.find((f) => f.value === search.status)?.value ?? "";
  const kind = commentKind(search.kind);
  const platform = platformFilter(search.platform);
  const page = pageNumber(search.page);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/community`);
  const path = { org_id: org, brand_id: brand };
  const status = (filter || undefined) as Status | undefined;
  const [brandRow, me, listed, waiting, accounts, publications, replies, triages, assistant, assisted, hello, greeted] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/comments", {
        params: {
          path,
          query: {
            status,
            kind: kind || undefined,
            platform: platform || undefined,
            limit: COMMENTS_PER_PAGE,
            offset: offsetOf(page, COMMENTS_PER_PAGE),
          },
        },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/comments/waiting", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publishing/accounts", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/replies", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/comment-triages", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-assistant", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-assistant/answers", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/first-hello/{kind}", { params: { path: { ...path, kind: "comments" } } })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/first-hello-answers", { params: { path } }).then(data),
  ]);
  // Never more than a page, even from an API that does not page yet.
  const comments = listed.slice(0, COMMENTS_PER_PAGE);
  const rights = rightsIn(me, org);
  const canDecide = can(rights, "actions.execute");
  const accountName = new Map(accounts.map((a) => [a.account_id, a.display_name]));
  const adaptationOf = new Map(publications.map((p) => [p.id, p.adaptation_id]));
  const answers = repliesByComment(replies);
  const assistantAnswers = answersByComment(assisted);
  const assistantNow = assistantSummary(assistant);
  const helloAnswers = firstHelloByComment(greeted);
  const helloNow = firstHelloSummary(hello);
  // The newest things First Hello did with comments on this page, for the panel (no extra fetch).
  const byId = new Map(comments.map((c) => [c.id, c]));
  const helloLatest = [...greeted]
    .sort((x, y) => y.created_at.localeCompare(x.created_at))
    .flatMap((answer) => {
      const comment = answer.comment_id ? byId.get(answer.comment_id) : undefined;
      const line = firstHelloLine(answer, replies);
      return comment && line ? [{ answer, comment, line }] : [];
    })
    .slice(0, 5);
  const zone = brandRow.timezone;
  const latest = triages[0];
  const latestText = latest ? triageText(latest) : null;
  const asking = latest !== undefined && OPEN_TRIAGE.has(latest.status);
  const now = new Date().getTime();
  // Needs a person and New are counted; the other tabs are not, so they page on without a total.
  const total = filter === "escalated" ? waiting.escalated : filter === "new" ? waiting.new : null;
  const pages = pageOf(total, page, COMMENTS_PER_PAGE, comments.length, "Comments");
  const pageLink = (n: number) =>
    pageHref(
      `${base}/community`,
      { status: filter || undefined, kind: kind || undefined, platform: platform || undefined },
      n,
    );
  return (
    <>
      <HashHighlight />
      <PageHeader
        title="Comments & messages"
        description={`Comments on your posts and private messages (WhatsApp, Instagram, Messenger), in one place. Replies are written by people and go out as the person who wrote them, unless you turn First Hello or the WhatsApp sales assistant on. Times are in ${zoneLabel(zone)}.`}
      />
      <Disclosure label="How comments are sorted" openLabel="Hide how comments are sorted" className="mb-4">
        <p className="max-w-2xl text-[0.8125rem] text-fg-muted">
          New comments and messages arrive each time the connected accounts sync. One that names a legal, press, safety
          or refund topic goes straight to a person (Needs a person). A WhatsApp STOP stops marketing messages to that
          number by itself. The AI can suggest a category and a reply, but only a person sends anything.
        </p>
      </Disclosure>
      <nav aria-label="Filter comments" className="mos-segmented mb-4">
        {FILTERS.map((f) => {
          const count = f.value === "escalated" ? waiting.escalated : f.value === "new" ? waiting.new : null;
          const label = count ? `${f.label} (${count})` : f.label;
          return f.value === filter ? (
            <span key={f.value} aria-current="page">
              {label}
            </span>
          ) : (
            <Link
              key={f.value}
              href={communityHref(base, { status: f.value, kind, platform })}
            >
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <nav aria-label="Comments or private messages" className="mos-segmented" data-testid="community-kinds">
          {COMMENT_KINDS.map((k) =>
            k.value === kind ? (
              <span key={k.value} aria-current="page">
                {k.label}
              </span>
            ) : (
              <Link key={k.value} href={communityHref(base, { status: filter, kind: k.value, platform })}>
                {k.label}
              </Link>
            ),
          )}
        </nav>
        <nav aria-label="Filter by platform" className="mos-chips items-center" data-testid="community-platforms">
          {PLATFORM_FILTERS.map((f) =>
            f.value === platform ? (
              <span key={f.value} aria-current="page" className="mos-chip">
                {f.value ? <ChannelLogo channel={f.value} size={14} /> : null}
                {f.label}
              </span>
            ) : (
              <Link key={f.value} className="mos-chip" href={communityHref(base, { status: filter, kind, platform: f.value })}>
                {f.value ? <ChannelLogo channel={f.value} size={14} /> : null}
                {f.label}
              </Link>
            ),
          )}
        </nav>
      </div>
      <Card className="mb-4 flex flex-col gap-2" data-testid="triage">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">Community manager</span>
          <Badge tone="accent">AI suggestions</Badge>
        </div>
        <p className="text-[0.8125rem] text-fg-muted">
          Suggests a category and drafts a reply in your brand&apos;s voice for new comments nobody has sorted. It never
          sends anything: you edit a suggested reply and send it yourself.
        </p>
        <Disclosure label="What the AI may see and do" openLabel="Hide what the AI may see and do">
          <p className="text-[0.8125rem] text-fg-muted">
            Comments a rule sent to a person are never given to it. It can send more comments to a person, but it cannot
            dismiss, handle or answer any.
          </p>
        </Disclosure>
        {latestText ? (
          <InlineAlert tone={latestText.tone} title={latestText.text}>
            {latest?.data_realm === "demo" ? "Demo data: the comments came from simulated accounts." : null}
          </InlineAlert>
        ) : null}
        {canDecide && !asking ? (
          <ActionForm action={askForTriage.bind(null, org, brand)} submitLabel="Suggest categories and replies" />
        ) : null}
      </Card>
      {hello.ready ? (
        <section className="mos-panel mb-4" data-testid="first-hello" aria-labelledby="first-hello-title">
          <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
            <Art name="message-circle" size={72} className="size-12 shrink-0 drop-shadow-md sm:size-14" />
            <div className="flex min-w-0 flex-1 basis-56 flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 id="first-hello-title" className="mos-panel-title">
                  First Hello
                </h2>
                <span className="mos-live" data-tone={hello.enabled ? (helloNow.tone === "success" ? undefined : "warning") : "quiet"}>
                  {hello.enabled ? "On" : "Off"}
                </span>
                <Badge tone="accent">AI</Badge>
              </div>
              <p className="text-[0.8125rem] text-fg-muted">
                Replies to comments on your posts as soon as they come in. It thanks people and answers simple
                questions in your brand&apos;s voice, and leaves complaints and anything risky to you.
              </p>
            </div>
            {canDecide ? (
              <div className="shrink-0">
                {hello.enabled ? (
                  <ActionForm action={setFirstHello.bind(null, org, brand, false)} submitLabel="Turn First Hello off" variant="secondary" />
                ) : (
                  <ActionForm action={setFirstHello.bind(null, org, brand, true)} submitLabel="Turn First Hello on" />
                )}
              </div>
            ) : null}
          </div>
          <InlineAlert tone={helloNow.tone} title={helloNow.text}>
            {hello.enabled && hello.channels.some((c) => !c.sends_alone) ? (
              <>
                To let it reply on its own, raise comment replies in{" "}
                <Link className="text-accent hover:underline" href={`${base}/autonomy`}>
                  AI permissions
                </Link>
                .
              </>
            ) : null}
          </InlineAlert>
          <ul className="mos-quiet-rows" data-testid="first-hello-switches">
            {(hello.switches ?? []).map((w) => {
              const now = switchState(w);
              return (
                <li key={`${w.platform}-${w.kind}`} className="mos-quiet-row" data-testid="first-hello-switch">
                  <ChannelLogo channel={w.platform} tile size={28} />
                  <span className="min-w-0">
                    <span className="mos-quiet-row-head">
                      {channelBrand(w.platform)?.name ?? w.platform} · {SWITCH_LABEL[w.kind]}
                    </span>
                    <span className="mos-quiet-row-body">
                      <span className="mos-tag" data-tone={now.tone}>
                        {now.text}
                      </span>
                    </span>
                  </span>
                  {canDecide && (w.ready || w.enabled) ? (
                    <ActionForm
                      action={setFirstHelloSwitch.bind(null, org, brand, w.platform, w.kind, !w.enabled)}
                      submitLabel={w.enabled ? "Turn off" : "Turn on"}
                      submitAriaLabel={`${w.enabled ? "Turn off" : "Turn on"} ${channelBrand(w.platform)?.name ?? w.platform} ${SWITCH_LABEL[w.kind].toLowerCase()}`}
                      variant={w.enabled ? "secondary" : "primary"}
                      size="sm"
                    />
                  ) : null}
                </li>
              );
            })}
          </ul>
          {canDecide ? (
            <ActionForm action={nameAssistant.bind(null, org, brand)} submitLabel="Save the name" variant="secondary">
              <Field
                id="assistant-name"
                label="Your assistant's name"
                hint="Said when First Hello tells a customer they are talking to an automated assistant. Leave it empty for “the automated assistant”."
              >
                <Input id="assistant-name" name="assistant_name" maxLength={40} defaultValue={hello.assistant_name ?? ""} />
              </Field>
            </ActionForm>
          ) : hello.assistant_name ? (
            <p className="text-[0.8125rem] text-fg-muted">Your assistant is {hello.assistant_name}.</p>
          ) : null}
          {hello.enabled ? <FirstHelloToday today={hello.today} testId="first-hello-today" /> : null}
          {helloLatest.length ? (
            <div className="flex flex-col gap-2">
              <span className="mos-figure-label">Latest from First Hello</span>
              <ul className="mos-quiet-rows" data-testid="first-hello-latest">
                {helloLatest.map(({ answer, comment, line }) => (
                  <li key={answer.id} className="mos-quiet-row">
                    <span className="mos-avatar" data-hue={(comment.author_name ?? "?").length % 6} aria-hidden="true">
                      {(comment.author_name?.trim()[0] ?? "?").toUpperCase()}
                      <ChannelLogo channel={answer.channel} tile size={18} className="mos-avatar-badge" />
                    </span>
                    <span className="min-w-0">
                      <span className="mos-quiet-row-head line-clamp-1">
                        {comment.author_name ? `${comment.author_name}: ` : ""}“{answer.text || comment.text}”
                      </span>
                      <span className="mos-quiet-row-body line-clamp-2">
                        <b className="font-semibold text-fg">{channelBrand(answer.channel)?.name ?? answer.channel}</b>
                        {" · "}
                        {answer.answer ? `“${answer.answer}”` : line.text}
                      </span>
                    </span>
                    <span className="flex flex-col items-end gap-1">
                      <span className="mos-tag" data-tone={HELLO_TONE[answer.status]}>
                        {HELLO_TAG[answer.status]}
                      </span>
                      {answer.replied_in_seconds !== null ? (
                        <span className="inline-flex items-center text-[0.75rem] text-fg-muted tabular-nums">
                          <Timer className="mos-figure-icon" aria-hidden="true" />
                          in {replyTime(answer.replied_in_seconds)}
                        </span>
                      ) : null}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          <Disclosure label="What First Hello may say and do" openLabel="Hide what First Hello may say and do">
            <p className="text-[0.8125rem] text-fg-muted">
              Only thanks and simple questions can go out on their own, and only when the AI was fully sure. A reply
              with a price, a number, a link or a promise comes to you, and so does every complaint, every legal, press,
              safety or refund topic, and anyone who asks for a person. It sends at most 50 replies a day on each
              channel by itself. If you answer a comment first, its reply is stopped.
            </p>
          </Disclosure>
        </section>
      ) : null}
      {assistant.ready ? (
        <Card className="mb-4 flex flex-col gap-2" data-testid="sales-assistant">
          <div className="flex items-start gap-4">
            <Art name="bot" size={72} className="size-14 shrink-0 drop-shadow-md sm:size-18" />
            <div className="flex min-w-0 flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[0.9375rem] font-semibold">WhatsApp sales assistant</span>
                <Badge tone={assistant.enabled ? "success" : "neutral"}>{assistant.enabled ? "On" : "Off"}</Badge>
                <Badge tone="accent">AI</Badge>
              </div>
              <p className="text-[0.8125rem] text-fg-muted">
                Answers customers who write to your WhatsApp number from your{" "}
                <Link className="text-accent hover:underline" href={`${base}/catalog`}>
                  products
                </Link>{" "}
                ({assistant.products} now), and hands the chat to you when it is not sure, when someone wants to
                order or book, or when someone is unhappy.
              </p>
            </div>
          </div>
          <InlineAlert tone={assistantNow.tone} title={assistantNow.text}>
            {assistant.enabled && assistant.level < 4 ? (
              <>
                To let it send on its own, raise WhatsApp replies in{" "}
                <Link className="text-accent hover:underline" href={`${base}/autonomy`}>
                  AI permissions
                </Link>
                .
              </>
            ) : null}
          </InlineAlert>
          <Disclosure label="What the assistant may say and do" openLabel="Hide what the assistant may say and do">
            <p className="text-[0.8125rem] text-fg-muted">
              It only states a price, a feature or availability that is in your products, and never promises a
              discount, a refund or a date. Every answer is checked before it goes: one with a price that is not in
              your products is thrown away and the chat comes to you. It never sees the customer&apos;s phone number,
              and a message about a legal, press, safety or refund topic is never given to it.
            </p>
          </Disclosure>
          {canDecide ? (
            assistant.enabled ? (
              <ActionForm
                action={setSalesAssistant.bind(null, org, brand, false)}
                submitLabel="Turn the assistant off"
                variant="secondary"
              />
            ) : assistant.products === 0 ? (
              <p className="text-[0.8125rem] text-fg-muted">Add your products first: the assistant answers from them.</p>
            ) : (
              <ActionForm action={setSalesAssistant.bind(null, org, brand, true)} submitLabel="Turn the assistant on" />
            )
          ) : null}
        </Card>
      ) : null}
      {comments.length === 0 && page > 1 ? (
        <Card>
          <EmptyState title="No more comments here">
            <Link className="text-accent hover:underline" href={pageLink(pages.previous ?? 1)}>
              Back to the previous page
            </Link>
          </EmptyState>
        </Card>
      ) : comments.length === 0 ? (
        <Card>
          <EmptyState title={filter ? "No comments here" : "No comments yet"}>
            Comments on your published posts arrive each time the account they were posted to syncs.
          </EmptyState>
        </Card>
      ) : (
        <>
        <PageLinks pages={pages} href={pageLink} label="Pages of comments" previousLabel="Previous comments" nextLabel="More comments" />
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
              assistant={assistantAnswers.get(c.id)}
              hello={helloAnswers.get(c.id)}
              canDecide={canDecide}
              canSeeContacts={can(rights, "contacts.read")}
              window={replyWindow(c, now)}
            />
          ))}
        </ul>
        <PageLinks pages={pages} href={pageLink} label="More comments" previousLabel="Previous comments" nextLabel="More comments" />
        </>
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
  assistant,
  hello,
  canDecide,
  canSeeContacts,
  window,
}: {
  c: Comment;
  org: string;
  brand: string;
  zone: string;
  account: string;
  adaptation: string | undefined;
  replies: Reply[];
  assistant: AssistantAnswer | undefined;
  hello: FirstHelloAnswer | undefined;
  canDecide: boolean;
  /** Contacts are opened only with contacts.read: others get no link that ends in "not found". */
  canSeeContacts: boolean;
  window: ReplyWindow | null;
}) {
  const status = commentStatus(c.status);
  const category = categoryText(c);
  const decide = (to: Status) => decideComment.bind(null, org, brand, c.id, to);
  // The agent's draft fills the reply box until someone has replied.
  const drafted = replies.length === 0 ? assistantDraft(assistant) : null;
  const suggested = replies.length === 0 ? (drafted?.text ?? c.suggested_reply) : null;
  const said = assistant ? assistantLine(assistant, replies) : null;
  const greeted = hello ? firstHelloLine(hello, replies) : null;
  const blocked = replyBlockedText(c.reply_blocked);
  const canReply = canDecide && blocked === null && (window === null || window.kind === "open");
  const limit = commentReplyLimit(c.channel);
  // The sales assistant's hand-off says why on its own line: the reason is not shown twice.
  const why = c.escalated_because && assistant?.status !== "handed_off" ? escalationReason(c.escalated_because) : null;
  return (
    <li id={`comment-${c.id}`} className="scroll-mt-24 rounded-2xl target:ring-2 target:ring-accent data-[hashed=true]:ring-2 data-[hashed=true]:ring-accent">
      <Card className="flex flex-col gap-2" data-testid="comment">
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="font-medium">{c.author_name}</span>
          <span className="text-fg-muted">
            on {account} · {inZone(c.commented_at, zone)}
          </span>
          {c.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        <p className="whitespace-pre-wrap wrap-anywhere">{c.text}</p>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[0.8125rem] text-fg-muted">
          {category ? <span>Category: {category}</span> : <span>Not categorized yet</span>}
          {why ? <span data-testid="escalated-because">Why a person: {why}</span> : null}
          {window !== null ? (
            c.contact_id && canSeeContacts ? (
              <span>
                WhatsApp message ·{" "}
                <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/contacts/${c.contact_id}`}>
                  Open {c.author_name}&apos;s contact
                </Link>
              </span>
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
          {c.note ? <span className="wrap-anywhere">Note: {c.note}</span> : null}
        </div>
        {c.suggestion_note ? (
          <p className="text-[0.8125rem] text-fg-muted" data-testid="suggestion-note">
            The AI&apos;s note ({c.suggestion_confidence ?? "unknown"} confidence): {c.suggestion_note}
          </p>
        ) : null}
        {said ? (
          <p className="flex flex-wrap items-center gap-2 text-[0.8125rem]" data-testid="assistant-line">
            <Badge tone={said.tone}>Sales assistant</Badge>
            <span className="text-fg-muted">{said.text}</span>
          </p>
        ) : null}
        {greeted ? (
          <p className="flex flex-wrap items-center gap-2 text-[0.8125rem]" data-testid="first-hello-line">
            <Badge tone={greeted.tone}>First Hello</Badge>
            <span className="text-fg-muted">{greeted.text}</span>
          </p>
        ) : null}
        {replies.length ? (
          <ul className="flex flex-col gap-2 border-l-2 border-border pl-3" aria-label="Replies">
            {replies.map((r) => {
              const status = replyStatus(r.status);
              return (
                <li key={r.id} className="flex flex-col gap-1 text-[0.8125rem]" data-testid="reply">
                  <span className="flex flex-wrap items-center gap-2">
                    <Badge tone={status.tone}>{status.label}</Badge>
                    {r.requested_by_agent ? <Badge tone="accent">By the sales assistant (AI)</Badge> : null}
                    <span className="text-fg-muted">{inZone(r.verified_at ?? r.created_at, zone)}</span>
                    {r.url ? (
                      <a className="text-accent hover:underline" href={r.url} target="_blank" rel="noreferrer">
                        Open the reply
                      </a>
                    ) : null}
                  </span>
                  <span className="whitespace-pre-wrap wrap-anywhere">{r.text}</span>
                  {/* With no reply possible, the reason is said once, below (W2-8). */}
                  {r.reason && !(blocked !== null && r.status === "failed") ? (
                    <span className="text-fg-muted">{r.reason}</span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}
        {blocked !== null ? (
          <p className="text-[0.8125rem] text-fg-muted" data-testid="reply-blocked">
            {blocked}
          </p>
        ) : window !== null && c.status !== "handled" && c.status !== "dismissed" ? (
          <p className="text-[0.8125rem] text-fg-muted" data-testid="reply-window">
            {windowText(window, zone)}{" "}
            <Term term={GLOSSARY.service_window.term} explanation={GLOSSARY.service_window.explanation}>
              About the 24-hour reply window
            </Term>
          </p>
        ) : null}
        {canReply ? (
          <ActionForm action={replyToComment.bind(null, org, brand, c.id, randomUUID())} submitLabel="Send reply" resetOnSuccess>
            <Field
              id={`reply-${c.id}`}
              label="Reply"
              hint={
                c.status === "escalated" && !drafted
                  ? `This ${c.channel === "whatsapp" ? "message" : "comment"} was sent to a person: you are that person. Check what you promise.`
                  : drafted
                    ? drafted.hint
                    : suggested
                    ? "Drafted by the community manager (AI). Edit it before you send: it goes out as you, once your rules allow it."
                    : window !== null
                      ? "Sent as you to the customer's WhatsApp, once your rules allow it (at most 4,096 characters)."
                      : `Sent as you, once your rules allow it (at most ${limit.toLocaleString("en-IN")} characters).`
              }
            >
              <Textarea
                id={`reply-${c.id}`}
                name="text"
                rows={suggested ? 3 : 2}
                defaultValue={suggested ?? ""}
                maxLength={limit}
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
                  <Select id={`category-${c.id}`} name="category" defaultValue="">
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
  if (window.kind === "no_number") return NO_NUMBER_ADVICE;
  const when = window.closes ? ` at ${inZone(window.closes, zone)}` : "";
  return `The 24-hour reply window closed${when}. ${CLOSED_WINDOW_ADVICE}`;
}
