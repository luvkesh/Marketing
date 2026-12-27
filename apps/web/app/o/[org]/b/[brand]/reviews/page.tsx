import { randomUUID } from "node:crypto";

import { SITE_NAME } from "@/lib/site";
import { Badge, Card, Disclosure, EmptyState, Field, PageHeader, Textarea } from "@mos/ui";
import { HashHighlight } from "@/components/hash-highlight";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { PageLinks } from "@/components/page-links";
import { api, data } from "@/lib/api";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { inZone } from "@/lib/publishing";
import {
  FILTERS,
  channelLabel,
  flagLabel,
  MAX_REPLY,
  maxReply,
  shownFlags,
  reviewReplyStatus,
  reviewStatus,
  stars,
} from "@/lib/reviews";
import { zoneLabel } from "@/lib/when";
import { can, rightsIn } from "@/lib/roles";

import { decideReview, replyToReview } from "./actions";

type Review = components["schemas"]["ReviewOut"];
type Reply = components["schemas"]["ReviewReplyOut"];
type Metric = components["schemas"]["ChannelNumbersOut"]["average_rating"];
type Flag = Review["flags"][number];

/** Reviews on one page (speed hunt 3: 200 of 348 were shown and the rest could not be reached). */
const REVIEWS_PER_PAGE = 50;

/** Reviews of the brand's business listing and apps (growth backlog EG.2), read by each
 * connected account's sync. Replies go out only through the Action Gateway. */
export default async function Reviews({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ flag?: string; page?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const filter = FILTERS.find((f) => f.value === search.flag)?.value ?? "";
  const page = pageNumber(search.page);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/reviews`);
  const path = { org_id: org, brand_id: brand };
  const flag = (filter || undefined) as Flag | undefined;
  const [brandRow, me, reviews, total, numbers, replies] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/reviews", {
        params: { path, query: { flag, limit: REVIEWS_PER_PAGE, offset: offsetOf(page, REVIEWS_PER_PAGE) } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/reviews/count", { params: { path, query: { flag } } })
      .then((r) => data(r).count),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/reviews/numbers", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/review-replies", { params: { path } }).then(data),
  ]);
  const rights = rightsIn(me, org);
  const canAct = can(rights, "actions.execute");
  const zone = brandRow.timezone;
  const byReview = new Map<string, Reply[]>();
  for (const r of [...replies].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
    byReview.set(r.review_id, [...(byReview.get(r.review_id) ?? []), r]);
  }
  const pages = pageOf(total, page, REVIEWS_PER_PAGE, reviews.length, "Reviews");
  const pageLink = (n: number) => pageHref(`${base}/reviews`, { flag: filter || undefined }, n);
  return (
    <>
      <HashHighlight />
      <PageHeader
        title="Reviews"
        description={`What customers say about you on Google, Google Play and the App Store, and your replies. Times are in ${zoneLabel(zone)}.`}
      />
      <Disclosure label="How reviews arrive and are sorted" openLabel="Hide how reviews are sorted" className="mb-4">
        <p className="max-w-2xl text-[13px] text-fg-muted">
          Reviews arrive each time a connected listing or app syncs. Google Play shares only the last 7 days of reviews,
          so older ones appear only if they were read before. A review of 1 or 2 stars, or one that complains, is marked
          Complaint; one about legal, press, safety or refund topics needs a person. Replies are written by people and go out
          as the person who wrote them, once your rules allow it: no one else approves them first unless one of your rules
          asks for that.
        </p>
      </Disclosure>
      <Card className="mb-4" data-testid="review-numbers">
        <h2 className="mb-2 font-medium">Last 28 days</h2>
        {numbers.length === 0 ? (
          <p className="text-[13px] text-fg-muted">
            No reviews read yet: {SITE_NAME} is still finishing its links with Google listings and app stores.
          </p>
        ) : (
          <ul className="flex flex-col gap-2 text-[13px]">
            {numbers.map((n) => (
              <li key={`${n.channel}-${n.data_realm}`} className="flex flex-wrap items-baseline gap-3">
                <span className="font-medium">{channelLabel(n.channel)}</span>
                <span className="text-fg-muted">{n.reviews === 1 ? "1 review" : `${n.reviews} reviews`}</span>
                <span>
                  Average rating: <Value m={n.average_rating} />
                </span>
                <span>
                  Complaints: <Value m={n.complaint_share} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <nav aria-label="Filter reviews" className="mos-segmented mb-4">
        {FILTERS.map((f) =>
          f.value === filter ? (
            <span key={f.value} aria-current="page">
              {f.label}
            </span>
          ) : (
            <Link
              key={f.value}
              href={f.value ? `${base}/reviews?flag=${f.value}` : `${base}/reviews`}
            >
              {f.label}
            </Link>
          ),
        )}
      </nav>
      {reviews.length === 0 && page > 1 ? (
        <Card>
          <EmptyState title="No more reviews here">
            <Link className="text-accent hover:underline" href={pageLink(pages.previous ?? 1)}>
              Back to the last page
            </Link>
          </EmptyState>
        </Card>
      ) : reviews.length === 0 ? (
        <Card>
          {filter ? (
            <EmptyState title="No reviews here">No reviews of this kind right now.</EmptyState>
          ) : (
            <EmptyState title="No reviews yet">
              Reviews of your Google business listing, Google Play app and App Store app will arrive here.{" "}
              {SITE_NAME} is still finishing its links with them; once one is open, you connect it under Connected
              accounts.
            </EmptyState>
          )}
        </Card>
      ) : (
        <>
        <PageLinks pages={pages} href={pageLink} label="Pages of reviews" previousLabel="Newer reviews" nextLabel="Older reviews" />
        <ul className="flex flex-col gap-3" data-testid="reviews">
          {reviews.map((r) => (
            <ReviewItem
              key={r.id}
              r={r}
              org={org}
              brand={brand}
              zone={zone}
              replies={byReview.get(r.id) ?? []}
              canAct={canAct}
            />
          ))}
        </ul>
        <PageLinks pages={pages} href={pageLink} label="More reviews" previousLabel="Newer reviews" nextLabel="Older reviews" />
        </>
      )}
    </>
  );
}

function Value({ m }: { m: Pick<Metric, "value" | "status" | "unit" | "currency" | "classification" | "reason" | "data_realm"> }) {
  return (
    <MetricValue
      value={m.value}
      status={m.status}
      unit={m.unit}
      currency={m.currency ?? null}
      classification={m.classification}
      reason={m.reason}
      realm={m.data_realm}
    />
  );
}

function ReviewItem({
  r,
  org,
  brand,
  zone,
  replies,
  canAct,
}: {
  r: Review;
  org: string;
  brand: string;
  zone: string;
  replies: Reply[];
  canAct: boolean;
}) {
  const status = reviewStatus(r.status);
  const pending = replies.some((p) => ["queued", "awaiting_approval", "unknown"].includes(p.status));
  const limit = maxReply(r.channel);
  return (
    <li id={`review-${r.id}`} className="scroll-mt-24 rounded-2xl target:ring-2 target:ring-accent data-[hashed=true]:ring-2 data-[hashed=true]:ring-accent">
      <Card className="flex flex-col gap-2" data-testid="review">
        <div className="flex flex-wrap items-center gap-2 text-[13px]">
          <Badge tone={status.tone}>{status.label}</Badge>
          <span aria-label={`${r.rating} of 5 stars`} className="text-warning">
            {stars(r.rating)}
          </span>
          <span className="font-medium">{r.author_name}</span>
          <span className="text-fg-muted">
            on {channelLabel(r.channel)} · {inZone(r.reviewed_at, zone)}
          </span>
          {shownFlags(r.flags, r.status).map((f) => {
            const l = flagLabel(f);
            return (
              <Badge key={f} tone={l.tone}>
                {l.label}
              </Badge>
            );
          })}
          {r.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        {r.text ? <p className="whitespace-pre-wrap wrap-anywhere">{r.text}</p> : <p className="text-fg-muted">Rating only, no text.</p>}
        {r.reply_text ? (
          <p className="whitespace-pre-wrap wrap-anywhere border-l-2 border-border pl-3 text-[13px]">
            <span className="text-fg-muted">Your reply on the platform: </span>
            {r.reply_text}
          </p>
        ) : null}
        {replies.length ? (
          <ul className="flex flex-col gap-2 border-l-2 border-border pl-3" aria-label="Replies from here">
            {replies.map((p) => {
              const s = reviewReplyStatus(p.status);
              return (
                <li key={p.id} className="flex flex-col gap-1 text-[13px]" data-testid="review-reply">
                  <span className="flex flex-wrap items-center gap-2">
                    <Badge tone={s.tone}>{s.label}</Badge>
                    <span className="text-fg-muted">{inZone(p.verified_at ?? p.created_at, zone)}</span>
                  </span>
                  <span className="whitespace-pre-wrap wrap-anywhere">{p.text}</span>
                  {p.reason ? <span className="text-fg-muted">{p.reason}</span> : null}
                </li>
              );
            })}
          </ul>
        ) : null}
        {canAct && !pending ? (
          <Disclosure label={r.reply_text ? "Change your reply" : "Write a reply"} openLabel="Hide the reply" keepMounted>
            <ActionForm action={replyToReview.bind(null, org, brand, r.id, randomUUID())} submitLabel="Send reply" resetOnSuccess className="mt-2 flex flex-col gap-4">
              <Field
                id={`reply-${r.id}`}
                label={r.reply_text ? "Change your reply" : "Reply"}
                hint={
                  r.flags.includes("complaint")
                    ? "Goes out as you, once your rules allow it, with no one else approving it first. Check what you promise."
                    : limit
                      ? `Sent as you once your rules allow it (Google Play allows at most ${limit} characters).`
                      : "Sent as you, once your rules allow it."
                }
              >
                <Textarea id={`reply-${r.id}`} name="text" rows={2} maxLength={limit ?? MAX_REPLY} required />
              </Field>
            </ActionForm>
          </Disclosure>
        ) : null}
        {canAct && (r.status === "new" || r.status === "dismissed") ? (
          <div className="flex flex-wrap gap-2 border-t border-border pt-2">
            {r.status === "new" ? (
              <ActionForm action={decideReview.bind(null, org, brand, r.id, "dismissed")} submitLabel="Set aside" variant="secondary" />
            ) : r.status === "dismissed" ? (
              <ActionForm action={decideReview.bind(null, org, brand, r.id, "new")} submitLabel="Back to new" variant="secondary" />
            ) : null}
          </div>
        ) : null}
      </Card>
    </li>
  );
}
