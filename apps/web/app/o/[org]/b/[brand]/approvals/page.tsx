import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import { Inbox } from "lucide-react";
import Link from "next/link";
import { Fragment } from "react";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import { SelfApproveForm, WithdrawForm } from "@/components/self-approve-form";
import { api, data, ownRoles } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  APPROVAL_STATUSES,
  askedBy,
  closedLabel,
  closedMessage,
  closedText,
  commentLabel,
  isDemoRequest,
  requestLink,
  contentEntries,
  uniqueEntries,
  decidedMessage,
  pauseCover,
  outcomeLink,
  outcomeWithPublication,
  ownRequest,
  platformWords,
  OWN_REQUEST_NOTE,
  SELF_APPROVED_LABEL,
  reasonText,
  referenceEntries,
  requestPlace,
  STATUS_LABEL,
  technicalEntries,
  withoutPlace,
  statusBadge,
  contentHeading,
  statusFrom,
  timeLeft,
  TOGETHER_FORM,
  TOGETHER_MAX,
  whoMayDecide,
} from "@/lib/approvals";
import { waitingStatements } from "@/lib/home";
import { adRequestEntries } from "@/lib/ad-approvals";
import { platformLabel } from "@/lib/integrations";
import { formatMinor } from "@/lib/money";
import { actionName, departmentName } from "@/lib/names";
import { DEFAULT_TIME, myDigest } from "@/lib/scheduled-tasks";
import { handPostsWaiting, planningWaiting, STUDIO_WAITING_LIMIT, studioWaiting, studioWaitingLine } from "@/lib/studio-review";
import { changesInReview } from "@/lib/site-reviews";
import { changeKindLabel, reviewsWaiting } from "@/lib/sites";
import { dateTime } from "@/lib/when";
import { pauseState } from "@/lib/pauses";
import { can, rightsIn, roleIn } from "@/lib/roles";
import { phoneHint } from "@/lib/countries";
import { orgCountry } from "@/lib/preferences-server";
import { count } from "@/lib/numbers";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { PageLinks } from "@/components/page-links";
import { readyMonths } from "@/lib/month-review";
import { monthLabel } from "@/lib/monthly-plans";

import { approveTogether, decideApproval, emailMeDaily, removeMyNumber, saveMyNumber, whatsappMeDaily } from "./actions";

// The API's most per page. More than this many waiting is rare, and the page says so.
const SHOWN_MAX = 200;
// Decided and expired requests, a page at a time (speed hunt 3: 200 of 577 expired, no way on).
const DONE_PER_PAGE = 50;

export default async function Approvals({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{
    status?: string | string[];
    decided?: string | string[];
    closed?: string | string[];
    page?: string | string[];
  }>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const status = statusFrom(query.status);
  // Waiting requests can be decided, so the newest 200 are shown and deciding brings the
  // older ones in; the other tabs page through all of them.
  const waitingTab = status === "pending";
  const perPage = waitingTab ? SHOWN_MAX : DONE_PER_PAGE;
  const page = waitingTab ? 1 : pageNumber(query.page);
  const closed = closedMessage(query.closed);
  const base = `/o/${org}/b/${brand}/approvals`;
  const client = await api(base);
  const studio = <S extends "in_review" | "in_qa">(waiting: S) => ({
    params: { path: { org_id: org, brand_id: brand }, query: { status: waiting, limit: STUDIO_WAITING_LIMIT } },
  });
  const [timeZone, me, approvals, approvalTotal, members, briefs, masters, adaptations, accounts, publications, decisions, claims, pauses, roles] =
    await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/me").then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals", {
        params: { path: { org_id: org, brand_id: brand }, query: { status, limit: perPage, offset: offsetOf(page, perPage) } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals/count", {
        params: { path: { org_id: org, brand_id: brand }, query: { status } },
      })
      .then((r) => data(r).count),
    // Only to name the person who asked: if the team cannot be read, it says "A person".
    client
      .GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: org } } })
      .then((r) => r.data ?? [])
      .catch(() => []),
    // Studio drafts that wait for this person's review (lib/studio-review.ts); a list that
    // cannot be read is left out rather than failing the page.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", studio("in_review"))
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content", studio("in_qa"))
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", studio("in_qa"))
      .then((r) => r.data ?? null)
      .catch(() => null),
    // Only to name the account a post goes to and when: without them, the request says less.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => r.data ?? [])
      .catch(() => []),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => r.data ?? [])
      .catch(() => []),
    // Strategies and month plans that wait for a person's yes (who may decide is the API's).
    status === "pending"
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/waiting-decisions", { params: { path: { org_id: org, brand_id: brand } } })
          .then((r) => r.data ?? null)
          .catch(() => null)
      : Promise.resolve(null),
    // Statements waiting for this person's yes, counted in the top bar and on Home the same
    // way (lib/waiting.ts); decided on Statements. Unread, they are left out.
    status === "pending"
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", { params: { path: { org_id: org, brand_id: brand } } })
          .then((r) => r.data ?? null)
          .catch(() => null)
      : null,
    // Whether a pause holds back what is approved now; unread, the message says nothing of it.
    client
      .GET("/api/v1/orgs/{org_id}/governance/pauses", { params: { path: { org_id: org } } })
      .then((r) => r.data ?? null)
      .catch(() => null),
    // "Who may decide" names the business's own roles too.
    ownRoles(client, org),
  ]);
  const path = { org_id: org, brand_id: brand };
  // Ad requests name their ad account and campaign (lib/ad-approvals.ts).
  const [adAccountsList, adCampaignsList] = approvals.some((a) => a.action_request.action_type.startsWith("ads."))
    ? await Promise.all([
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path } })
          .then((r) => r.data ?? [])
          .catch(() => []),
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns", { params: { path, query: { limit: 200 } } })
          .then((r) => r.data ?? [])
          .catch(() => []),
      ])
    : [[], []];
  const accountNames = new Map(adAccountsList.map((x) => [x.id, x]));
  const campaignNames = new Map(adCampaignsList.map((x) => [x.id, x.name]));
  const decided = decidedMessage(query.decided, pauses ? pauseCover(pauseState(pauses, brand)) : "none");
  const rights = rightsIn(me, org);
  const drafts =
    status === "pending"
      ? [
          ...(studioWaiting({ briefs, masters, adaptations }, me.id, rights, `/o/${org}/b/${brand}`) ?? []),
          ...planningWaiting(decisions, `/o/${org}/b/${brand}`),
          ...handPostsWaiting(publications, rights, `/o/${org}/b/${brand}`),
        ]
      : [];
  const canDecide = can(rights, "approvals.decide");
  const who = { roles, reader: roleIn(me, org) };
  const statements = waitingStatements(claims ?? []);
  // Website changes in review are decided on their own page; they are listed here so the
  // person who may approve them finds them where approvals are.
  // Only those this person may decide are listed as waiting, as Home and the top bar count
  // them: a change whose checks failed waits for its writer to edit it, not for a yes.
  const inReview = status === "pending" ? ((await changesInReview(client, org, brand)) ?? []) : [];
  const reviews = reviewsWaiting(inReview, rights, me.id);
  const now = new Date();
  // Ticking is offered once two or more waiting requests may be approved together.
  const mine = (a: (typeof approvals)[number]) => ownRequest(a.action_request, me.id);
  const together =
    canDecide && approvals.filter((a) => a.status === "pending" && a.low_risk && !mine(a)).length >= 2;
  const when = (iso: string) => dateTime(iso, timeZone);
  // The daily email is a person's own schedule: offered to those who may decide, and only
  // where this site can send it.
  const [kinds, tasks, channels] = canDecide
    ? await Promise.all([
        client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-task-kinds", { params: { path } }).then((r) => data(r)),
        client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", { params: { path } }).then((r) => data(r)),
        client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/my-notice-channels", { params: { path } }).then((r) => data(r)),
      ])
    : [[], [], null];
  const digestKind = kinds.find((k) => k.key === "approval_digest");
  const digest = myDigest(tasks, me.id);
  const mayDigest = status === "pending" && Boolean(digestKind?.can_manage);
  const offerDigest = mayDigest && Boolean(channels?.email_available);
  // The same list on WhatsApp, from the product's own number, where this site has one.
  const offerWhatsApp = mayDigest && Boolean(channels?.whatsapp_available);
  const whatsappDigest = myDigest(tasks, me.id, "whatsapp");
  const myNumber = channels?.whatsapp_number ?? null;
  // The example number in the hint is one from the business's own country.
  const numberHint = offerWhatsApp && !myNumber ? phoneHint(await orgCountry(client, org)) : "";

  // Months whose AI-team posts are all written and wait for one yes (the month review).
  const months = readyMonths(
    await client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => r.data ?? [])
      .catch(() => []),
  );

  return (
    <>
      <PageHeader
        title="Approvals"
        description={
          canDecide
            ? "What your AI team wants to do next. Nothing here goes ahead without your yes. If it changes after you approve, it must ask again, and each request expires after 48 hours."
            : `What your AI team wants to do next. Nothing here goes ahead without a yes: ${whoMayDecide("approvals.decide", who).replace(/^Your/, "your")} decide. If it changes after the yes, it must ask again, and each request expires after 48 hours.`
        }
      />
      <nav aria-label="Approval status" className="mos-segmented mb-6">
        {APPROVAL_STATUSES.map((s) => (
          <Link
            key={s}
            href={`${base}?status=${s}`}
            aria-current={s === status ? "page" : undefined}
          >
            {STATUS_LABEL[s]}
          </Link>
        ))}
      </nav>
      <div className="flex max-w-4xl flex-col gap-3">
        {decided ? (
          // The redirect after a decision lands here (#decided), so a phone shows it at the top.
          <div id="decided">
            <InlineAlert tone="success" title={decided} />
          </div>
        ) : null}
        {closed ? <InlineAlert tone="warning" title={closed} /> : null}
        {months.map((m) => (
          <InlineAlert key={m.month} tone="info" title={`${m.count} ${m.count === 1 ? "post" : "posts"} for ${monthLabel(m.month)} ready to approve together`}>
            <Link href={`/o/${org}/b/${brand}/calendar/month-review/${m.month}`} className="underline">
              Review the month
            </Link>
          </InlineAlert>
        ))}
        {drafts.length ? (
          <Card role="region" aria-label="Waiting for you in the Studio and in planning" className="flex flex-col gap-3">
            <div>
              <h2 className="font-medium">Waiting for you in the Studio and in planning</h2>
              <p className="text-[0.8125rem] text-fg-muted">
                Briefs, content, strategies and month plans sent for your yes, and posts to put up by hand. Open one to decide it on its own page.
              </p>
            </div>
            <ul className="flex flex-col divide-y divide-border text-sm">
              {drafts.map((d) => (
                <li key={`${d.kind}-${d.id}`} className="py-2 first:pt-0 last:pb-0">
                  <Link className="text-accent hover:underline" href={d.href}>
                    {studioWaitingLine(d)}
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
        {statements.length ? (
          <Card role="region" aria-label="Statements waiting for your yes" className="flex flex-col gap-3">
            <div>
              <h2 className="font-medium">Statements waiting for your yes</h2>
              <p className="text-[0.8125rem] text-fg-muted">
                Claims your team wants to make about the brand. Open one on Approved statements to read its evidence and approve
                or reject it.
              </p>
            </div>
            <ul className="flex flex-col divide-y divide-border text-sm">
              {statements.map((c) => (
                <li key={c.id} className="py-2 first:pt-0 last:pb-0">
                  <Link className="line-clamp-2 text-accent wrap-break-word hover:underline" href={`/o/${org}/b/${brand}/claims#claim-${c.id}`}>
                    {c.claim_text}
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
        {reviews.forYou.length > 0 || reviews.yours > 0 ? (
          <Card role="region" aria-label="Website changes to review" className="flex flex-col gap-2" data-testid="site-reviews">
            <h2 className="font-medium">Website changes waiting for review</h2>
            <p className="text-[0.8125rem] text-fg-muted">
              Each is approved or rejected on its own page, where you see the page before and after.{" "}
              {can(rights, "content.approve")
                ? "Someone other than its writer decides."
                : `${whoMayDecide("content.approve", who)} decide them.`}
            </p>
            {reviews.forYou.length > 0 ? (
              <ul className="flex flex-col gap-1 text-[0.8125rem]">
                {reviews.forYou.map((r) => (
                  <li key={r.change.id} className="flex flex-wrap items-baseline gap-2">
                    <Link
                      className="font-medium text-accent hover:underline"
                      href={`/o/${org}/b/${brand}/website/${r.site.id}/changes/${r.change.id}`}
                    >
                      {changeKindLabel(r.change)} of {r.change.path}
                    </Link>
                    <span className="text-fg-muted">
                      {r.site.name}
                      {r.change.submitted_at ? ` · sent for review ${when(r.change.submitted_at)}` : ""}
                    </span>
                    {r.change.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  </li>
                ))}
              </ul>
            ) : null}
            {reviews.yours > 0 ? (
              <p className="text-[0.8125rem] text-fg-muted">
                {reviews.forYou.length > 0 ? "And " : ""}
                {reviews.yours} of yours {reviews.yours === 1 ? "waits" : "wait"} for someone else.
              </p>
            ) : null}
          </Card>
        ) : null}
        {reviews.toFix.length > 0 ? (
          <Card role="region" aria-label="Your website changes to fix" className="flex flex-col gap-2" data-testid="site-fixes">
            <h2 className="font-medium">Your website changes that failed their checks</h2>
            <p className="text-[0.8125rem] text-fg-muted">
              A change whose checks failed cannot be approved. Edit it and check again: then it waits for a reviewer.
            </p>
            <ul className="flex flex-col gap-1 text-[0.8125rem]">
              {reviews.toFix.map((r) => (
                <li key={r.change.id} className="flex flex-wrap items-baseline gap-2">
                  <Link
                    className="font-medium text-accent hover:underline"
                    href={`/o/${org}/b/${brand}/website/${r.site.id}/changes/${r.change.id}`}
                  >
                    {changeKindLabel(r.change)} of {r.change.path}
                  </Link>
                  <span className="text-fg-muted">{r.site.name}</span>
                  <Link
                    className="text-accent hover:underline"
                    href={`/o/${org}/b/${brand}/website/${r.site.id}/draft?from=${encodeURIComponent(r.change.id)}`}
                  >
                    Edit and check again
                  </Link>
                  {r.change.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
        {approvals.length === 0 ? (
          <Card>
            <EmptyState
              icon={Inbox}
              title={
                status === "pending"
                  ? drafts.length || statements.length || reviews.forYou.length > 0
                    ? "No other requests are waiting for approval"
                    : "Nothing is waiting for approval"
                  : `Nothing under “${STATUS_LABEL[status]}”`
              }
            >
              When the AI prepares something its permissions do not let it do alone, it waits here for you.
            </EmptyState>
          </Card>
        ) : null}
        {together ? (
          // It comes after the requests (owner, 2026-12-30: a bulk review shows the content first
          // and asks for the approval below it). On phones it also stays at the bottom of the
          // screen while they scroll past, so its button is beside the ticks; the email and
          // WhatsApp offers follow it (CSS order only).
          <Card
            role="region"
            aria-label="Approve several at once"
            className="flex flex-col gap-3 max-sm:[@media(min-height:501px)]:sticky max-sm:bottom-3 max-sm:z-10 order-1 max-sm:gap-2 max-sm:bg-surface-raised max-sm:p-4 max-sm:shadow-lg"
          >
            <div>
              <h2 className="font-medium">Approve several at once</h2>
              <p className="text-[0.8125rem] text-fg-muted max-sm:sr-only">
                Tick the requests you have read, then approve them together, up to {TOGETHER_MAX} at a time. Anything
                that involves money, or that one of your rules holds back, is still approved on its own.
              </p>
            </div>
            <ActionForm
              id={TOGETHER_FORM}
              action={approveTogether.bind(null, org, brand)}
              submitLabel="Approve the ticked requests"
              className="flex flex-col gap-2"
            />
          </Card>
        ) : null}
        {waitingTab && approvals.length >= SHOWN_MAX ? (
          <InlineAlert
            tone="warning"
            title={`Showing the ${SHOWN_MAX} newest of ${count(approvalTotal)} waiting requests. Decide some to see the older ones, which expire first.`}
          />
        ) : null}
        {!waitingTab ? (
          <PageLinks
            pages={pageOf(approvalTotal, page, perPage, approvals.length, "Requests")}
            href={(n) => pageHref(base, { status }, n)}
            label="Pages of requests"
            previousLabel="Newer requests"
            nextLabel="Older requests"
          />
        ) : null}
        {approvals.map((a) => {
          const request = a.action_request;
          const label = actionName(request.action_type);
          const adCampaign = request.target_ref.ad_campaign_id;
          const place = requestPlace(request.target_ref, accounts, publications, when, now);
          const content =
            adRequestEntries(
              request.action_type,
              request.payload,
              request.target_ref,
              accountNames,
              platformLabel,
              typeof adCampaign === "string" ? campaignNames.get(adCampaign) : null,
            ) ?? uniqueEntries([
              ...place,
              ...contentEntries(request.payload, timeZone),
              ...contentEntries(withoutPlace(request.target_ref, place.length > 0), timeZone),
            ]);
          const references = referenceEntries(request.payload, request.target_ref);
          const technical = technicalEntries(request.payload, request.target_ref);
          const outcome = a.outcome ? outcomeWithPublication(a.outcome, request.target_ref, publications, when, request.action_type) : null;
          const opens = requestLink(`/o/${org}/b/${brand}`, request);
          return (
            <Card key={a.id} role="region" aria-label={`${label} request`} className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-medium">{label}</h2>
                <Badge tone={statusBadge(a).tone}>{statusBadge(a).label}</Badge>
                {a.status === "pending" ? (
                  <span className="text-[0.8125rem] text-fg-muted">{timeLeft(a.expires_at, now)}</span>
                ) : null}
                {isDemoRequest(request) ? <Badge tone="warning">Demo data</Badge> : null}
                {opens ? (
                  <Link className="text-[0.8125rem] text-accent hover:underline" href={opens.href}>
                    {opens.label}
                  </Link>
                ) : null}
              </div>
              <dl className="grid grid-cols-[minmax(0,1fr)] gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[10rem_minmax(0,1fr)]">
                <dt className="text-fg-muted">Asked by</dt>
                <dd>{askedBy(request, me.id, members)}</dd>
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
                <h3 className="mb-2 text-[0.8125rem] font-medium text-fg-muted">
                  {a.status === "pending" && (!canDecide || (mine(a) && !a.you_may_self_approve))
                    ? "What it asks to do"
                    : contentHeading(a.status)}
                </h3>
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
              <Disclosure>
                <dl className="grid grid-cols-[minmax(0,1fr)] gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[10rem_minmax(0,1fr)]">
                  <dt className="text-fg-muted">Department</dt>
                  <dd>{departmentName(request.department)}</dd>
                  {request.channel ? (
                    <>
                      <dt className="text-fg-muted">Channel</dt>
                      <dd>{platformWords(request.channel)}</dd>
                    </>
                  ) : null}
                  <dt className="text-fg-muted">Asked</dt>
                  <dd>{when(a.created_at)}</dd>
                  <dt className="text-fg-muted">Who may decide</dt>
                  <dd>{whoMayDecide(a.required_permission, who)}</dd>
                  {technical.map(([k, v], i) => (
                    <Fragment key={`t-${k}-${i}`}>
                      <dt className="text-fg-muted">{k}</dt>
                      <dd>{v}</dd>
                    </Fragment>
                  ))}
                  {references.map(([k, v], i) => (
                    <Fragment key={`${k}-${i}`}>
                      <dt className="text-fg-muted">{k}</dt>
                      <dd className="break-all">{v}</dd>
                    </Fragment>
                  ))}
                  <dt className="text-fg-muted">Check code</dt>
                  <dd className="break-all">
                    {a.payload_hash}
                    <span className="block text-fg-muted">
                      Made from exactly what you approve. If anything in it changes, the code changes and it must ask again.
                    </span>
                  </dd>
                </dl>
              </Disclosure>
              {a.status === "pending" && mine(a) && a.you_may_self_approve ? (
                <div className="grid gap-3 sm:grid-cols-2">
                  <SelfApproveForm action={decideApproval.bind(null, org, brand, a.id, "approve")} id={`self-${a.id}`} />
                  <WithdrawForm action={decideApproval.bind(null, org, brand, a.id, "withdraw")} id={`withdraw-${a.id}`} />
                </div>
              ) : a.status === "pending" && mine(a) ? (
                <div className="flex flex-col gap-3">
                  <p className="text-[0.8125rem] text-fg-muted">{OWN_REQUEST_NOTE}</p>
                  <WithdrawForm action={decideApproval.bind(null, org, brand, a.id, "withdraw")} id={`withdraw-${a.id}`} />
                </div>
              ) : a.status === "pending" && !canDecide ? (
                <p className="text-[0.8125rem] text-fg-muted">{whoMayDecide(a.required_permission, who)} decide this.</p>
              ) : null}
              {together && a.status === "pending" && a.low_risk && !mine(a) ? (
                <label className="flex min-h-11 items-center gap-2 text-sm sm:min-h-0">
                  <input type="checkbox" form={TOGETHER_FORM} name="approval" value={a.id} className="size-4 shrink-0" />
                  Tick to approve with others
                </label>
              ) : null}
              {a.status === "pending" && canDecide && !mine(a) ? (
                <div className="grid grid-cols-[minmax(0,1fr)] gap-3 sm:grid-cols-2">
                  {/* Both fields carry a hint line, so the two buttons sit on one line. */}
                  <ActionForm
                    action={decideApproval.bind(null, org, brand, a.id, "approve")}
                    submitLabel="Approve"
                    className="flex flex-col gap-2"
                  >
                    <Field id={`approve-${a.id}`} label="Comment (optional)" hint="Shown with the decision.">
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
                      <Input
                        id={`reject-${a.id}`}
                        name="comment"
                        maxLength={1000}
                        required
                        pattern=".*\S.*"
                        title="Write why you are rejecting it."
                      />
                    </Field>
                  </ActionForm>
                </div>
              ) : null}
            </Card>
          );
        })}
        {/* The digest settings come after the requests, so what waits is seen first (W2-15). */}
        {offerDigest ? (
          <Card role="region" aria-label="This list by email" className="flex flex-col gap-3 order-2">
            <div className="flex items-start gap-3">
              <Art name="mail" size={48} className="size-12 shrink-0" />
              <div className="min-w-0">
                <h2 className="font-medium">Get this list by email</h2>
                <p className="text-[0.8125rem] text-fg-muted">
                  {digest
                    ? `You get an email at ${digest.time_of_day.slice(0, 5)} on each day that something waits for your yes${digest.status === "paused" ? " (paused now)" : ""}. It goes to ${me.email}, and each link opens the request after you sign in.`
                    : `One email on each day that something waits for your yes, sent to ${me.email}. Each link opens the request on your phone after you sign in. Nothing is sent on days when nothing waits.`}
                </p>
              </div>
            </div>
            {digest ? (
              <Link href={`/o/${org}/b/${brand}/schedules`} className="text-sm font-medium text-accent hover:underline">
                Change the time or turn it off
              </Link>
            ) : (
              <ActionForm
                action={emailMeDaily.bind(null, org, brand)}
                submitLabel="Email me every day"
                className="flex flex-wrap items-end gap-3"
              >
                <Field id="digest-time" label="At what time">
                  <Input id="digest-time" type="time" name="time_of_day" defaultValue={DEFAULT_TIME} required className="w-32" />
                </Field>
              </ActionForm>
            )}
          </Card>
        ) : null}
        {offerWhatsApp ? (
          <Card role="region" aria-label="This list on WhatsApp" className="flex flex-col gap-3 order-2">
            <div className="flex items-start gap-3">
              <ChannelLogo channel="whatsapp" className="size-12 shrink-0" />
              <div className="min-w-0">
                <h2 className="font-medium">Get this list on WhatsApp</h2>
                <p className="text-[0.8125rem] text-fg-muted">
                  {whatsappDigest && myNumber
                    ? `You get a WhatsApp message at ${whatsappDigest.time_of_day.slice(0, 5)} on each day that something waits for your yes${whatsappDigest.status === "paused" ? " (paused now)" : ""}. It goes to ${myNumber}, and its button opens this list after you sign in.`
                    : myNumber
                      ? `Your number ${myNumber} is saved. Choose a time, and one message comes on each day that something waits for your yes.`
                      : "One WhatsApp message on each day that something waits for your yes, with a button that opens this list after you sign in. It says how many requests wait, never what they are."}
                </p>
              </div>
            </div>
            {myNumber ? (
              <>
                {whatsappDigest ? (
                  <Link href={`/o/${org}/b/${brand}/schedules`} className="text-sm font-medium text-accent hover:underline">
                    Change the time or turn it off
                  </Link>
                ) : (
                  <ActionForm
                    action={whatsappMeDaily.bind(null, org, brand)}
                    submitLabel="Message me every day"
                    className="flex flex-wrap items-end gap-3"
                  >
                    <Field id="whatsapp-digest-time" label="At what time">
                      <Input id="whatsapp-digest-time" type="time" name="time_of_day" defaultValue={DEFAULT_TIME} required className="w-32" />
                    </Field>
                  </ActionForm>
                )}
                <ActionForm
                  action={removeMyNumber.bind(null, org, brand)}
                  submitLabel="Remove my number"
                  variant="secondary"
                  className="flex flex-col gap-2"
                />
              </>
            ) : (
              <ActionForm
                action={saveMyNumber.bind(null, org, brand)}
                submitLabel="Save my number"
                className="flex flex-col gap-3"
              >
                <Field id="whatsapp-number" label="Your WhatsApp number" hint={numberHint}>
                  <Input id="whatsapp-number" type="tel" name="phone" autoComplete="tel" required className="max-w-xs" />
                </Field>
                <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" name="consent" value="yes" required className="mt-0.5 size-4 shrink-0" />
                  Yes, send me this daily message on WhatsApp at this number. I can remove my number here at any time.
                </label>
              </ActionForm>
            )}
          </Card>
        ) : null}
      </div>
    </>
  );
}
