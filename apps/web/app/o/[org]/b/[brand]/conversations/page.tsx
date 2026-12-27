import { randomUUID } from "node:crypto";

import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea, type Tone } from "@mos/ui";

import { HashHighlight } from "@/components/hash-highlight";
import type { components } from "@mos/api-client";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { engagementLine, matchLine, notYetLine, threadView } from "@/lib/conversations";
import { bodyAfterTitle } from "@/lib/inbox";
import { dayLabel } from "@/lib/periods";
import { inZone } from "@/lib/publishing";
import { zoneLabel } from "@/lib/when";
import { can, rightsIn } from "@/lib/roles";

import {
  addSource,
  approveDraft,
  changeSource,
  discardDraft,
  dismissThread,
  editDraft,
  postReply,
  readSource,
  recordPosted,
  restoreThread,
  setSourceStatus,
  writeDraft,
} from "./actions";

type Source = components["schemas"]["CommunitySourceOut"];
type Thread = components["schemas"]["CommunityThreadOut"];
type Draft = components["schemas"]["CommunityDraftOut"];
type Reply = components["schemas"]["CommunityExternalReplyOut"];
type Platform = components["schemas"]["CommunityPlatformOut"];
type Claim = { id: string; claim_text: string };
// Structural, so the API's answer (whose MetricValue period is a pair) fits as it is.
type Numbers = {
  as_of: string | null;
  source: { name: string } | null;
  values: Pick<
    components["schemas"]["MetricValue"],
    "kpi" | "status" | "value" | "unit" | "currency" | "classification" | "reason" | "provisional" | "data_realm"
  >[];
};

/** Approving a thread draft posts it as the person who approves (a public post in another
 * community), so it takes a role that may post: not the Approver role. */
const POSTER_NOTE =
  "An owner, admin or marketer who did not write it approves it, and it is posted as them.";
const PLATFORM: Record<string, string> = {
  reddit: "Reddit",
  discord: "Discord",
  stackexchange: "Stack Exchange",
  hackernews: "Hacker News",
  web: "The web",
};
const INTENT: Record<string, string> = {
  asking: "Asks for help",
  discussing: "Talks about it",
  unrelated: "Not about the brand's topics",
};
const CHECK: Record<string, string> = {
  "disclosure_present@1": "Say you are with the brand",
  "not_near_identical@1": "Too like another reply of the brand",
  "claims_usable@1": "A claim that is not approved",
  "figures_from_claims@1": "A number from no approved claim",
  "no_link@1": "No links here",
  "fits_platform@1": "Too long for the platform",
  "prohibited_terms@1": "A word the brand avoids",
  "ai_allowed@1": "No AI-written replies here",
};
// A reply's score is its votes on the platform (up less down on Reddit), not the thread's
// relevance score shown above it.
const NUMBER: Record<string, string> = { reply_score: "Votes", reply_answers: "Answers to it" };
const REPLY_STATUS: Record<string, { label: string; tone: Tone }> = {
  queued: { label: "Approved, not posted yet", tone: "info" },
  awaiting_approval: { label: "Waiting for an approval", tone: "warning" },
  awaiting_person: { label: "Post it yourself", tone: "warning" },
  posted: { label: "Posted", tone: "success" },
  unknown: { label: "Not sure it was posted", tone: "warning" },
  failed: { label: "Not posted", tone: "danger" },
};

/** Conversations beyond the brand's own accounts (backlog E6.8): communities the brand
 * watches, the threads found there with their scores, drafts and their checks, approvals,
 * posted replies and their numbers. */
export default async function Conversations({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ threads?: string }>;
}) {
  const { org, brand } = await params;
  // Threads set aside (dismissed here or in the Inbox) are listed on their own, to bring back.
  // Threads the brand answered (a reply posted) leave New and are listed under Answered.
  const view = threadView((await searchParams).threads);
  const aside = view === "dismissed";
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/conversations`);
  const path = { org_id: org, brand_id: brand };
  const [brandRow, me, platforms, sources, threads, drafts, replies, claimRows, accounts] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/community-platforms", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/community-sources", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/community-threads", {
        params: { path, query: aside ? { status: "dismissed" } : { status: "new", min_relevance: 1 } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/community-drafts", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/external-replies", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", { params: { path } }).then((r) => r.data ?? []),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path } }).then((r) => r.data ?? []),
  ]);
  // A figure in a reply must come from an approved statement the draft names.
  const claims: Claim[] = claimRows.filter((c) => c.status === "approved");
  const connected = new Set(accounts.filter((a) => a.status === "connected").map((a) => `${a.channel}:${a.data_realm}`));
  const posting = new Map(platforms.map((p) => [`${p.platform}:${p.realm}`, p.posting]));
  const posted = replies.filter((r) => r.status === "posted");
  const answered = new Set(posted.map((r) => r.thread_id));
  const shown = aside ? threads : threads.filter((t) => answered.has(t.id) === (view === "answered"));
  const numbers = new Map(
    await Promise.all(
      posted.map(async (r) => {
        const found = await client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/external-replies/{reply_id}/numbers", {
            params: { path: { ...path, reply_id: r.id } },
          })
          .then(data);
        return [r.id, found as Numbers] as const;
      }),
    ),
  );
  const rights = rightsIn(me, org);
  const canManage = can(rights, "actions.execute");
  const zone = brandRow.timezone;
  const sourceName = new Map(sources.map((s) => [s.id, s]));
  const draftsOf = group(drafts, (d) => d.thread_id);
  const repliesOf = group(replies, (r) => r.thread_id);
  const offered = platforms.filter((p) => p.available);
  const missing = platforms.filter((p) => !p.available && p.realm === "live");
  return (
    <>
      <HashHighlight />
      <PageHeader
        title="Community threads"
        description={`Where people talk about what you sell, beyond your own accounts: Reddit, Discord, Stack Exchange, Hacker News and the web. Every reply says it comes from your brand, follows that community's rules, and is approved by someone other than its writer. Where a platform does not let apps post, you post it yourself and paste the link. Times are in ${zoneLabel(zone)}.`}
      />
      <section aria-labelledby="sources" className="mb-6 flex flex-col gap-3">
        <h2 id="sources" className="text-[0.9375rem] font-semibold">
          Communities you watch
        </h2>
        {sources.length === 0 ? (
          <Card>
            <EmptyState title="No communities yet">Add a community and its rules to find threads there.</EmptyState>
          </Card>
        ) : (
          <ul className="flex flex-col gap-2">
            {sources.map((s) => (
              <SourceItem key={s.id} s={s} org={org} brand={brand} canManage={canManage} />
            ))}
          </ul>
        )}
        {canManage ? (
          <Card>
            <ActionForm action={addSource.bind(null, org, brand)} submitLabel="Watch this community" resetOnSuccess>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id="source-name" label="Name">
                  <Input id="source-name" name="name" maxLength={120} required pattern=".*\S.*" title="Give the community a name." />
                </Field>
                <Field id="source-platform" label="Where" hint="Only platforms the product can read are offered.">
                  <Select id="source-platform" name="platform" required>
                    {offered.map((p) => (
                      <option key={`${p.platform}:${p.realm}`} value={`${p.platform}:${p.realm}`}>
                        {p.name}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="source-place" label="Place" hint={placeHint(offered)}>
                  <Input id="source-place" name="place" maxLength={200} />
                </Field>
                <Field id="source-terms" label="Search terms" hint="Separated by commas.">
                  <Input id="source-terms" name="terms" maxLength={1000} />
                </Field>
              </div>
              <RulesFields idBase="source" />
            </ActionForm>
          </Card>
        ) : null}
        {missing.length ? (
          <ul className="flex flex-col gap-1 text-[0.8125rem] text-fg-muted" aria-label="Not connected yet">
            {missing.map((p) => (
              <li key={p.platform}>
                {notYetLine(PLATFORM[p.platform] ?? p.platform)}
              </li>
            ))}
          </ul>
        ) : null}
      </section>
      <section aria-labelledby="threads" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="threads" className="text-[0.9375rem] font-semibold">
            Threads found
          </h2>
          <nav aria-label="Which threads" className="mos-segmented">
            <Link href={`${base}/conversations`} aria-current={view === "new" ? "page" : undefined}>
              New
            </Link>
            <Link href={`${base}/conversations?threads=answered`} aria-current={view === "answered" ? "page" : undefined}>
              Answered
            </Link>
            <Link href={`${base}/conversations?threads=dismissed`} aria-current={aside ? "page" : undefined}>
              Set aside
            </Link>
          </nav>
        </div>
        {shown.length === 0 ? (
          <Card>
            {aside ? (
              <EmptyState title="Nothing set aside">Threads you dismiss here or set aside in the Inbox wait here.</EmptyState>
            ) : view === "answered" ? (
              <EmptyState title="Nothing answered yet">Threads move here once your reply is posted.</EmptyState>
            ) : (
              <EmptyState title="No threads yet">Read a community to find threads about the brand&apos;s topics.</EmptyState>
            )}
          </Card>
        ) : (
          <ul className="flex flex-col gap-3">
            {shown.map((t) => (
              <ThreadItem
                key={t.id}
                t={t}
                source={sourceName.get(t.source_id)}
                claims={claims}
                notConnected={(() => {
                  const src = sourceName.get(t.source_id);
                  if (!src || posting.get(`${src.platform}:${src.data_realm}`) !== "api") return false;
                  return !connected.has(`${src.platform}:${src.data_realm}`);
                })()}
                drafts={draftsOf.get(t.id) ?? []}
                replies={repliesOf.get(t.id) ?? []}
                numbers={numbers}
                me={me.id}
                base={base}
                org={org}
                brand={brand}
                zone={zone}
                canManage={canManage}
              />
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

/** A data source is named "<account> (<platform key>)"; people read only the account. */
const accountName = (name: string) => name.replace(/\s*\([a-z0-9_]+\)$/, "") || name;

/** What to type in Place for each platform offered, from the platform's own example. */
function placeHint(offered: Platform[]): string {
  const seen = new Set<string>();
  const parts: string[] = [];
  for (const p of offered) {
    if (seen.has(p.platform)) continue;
    seen.add(p.platform);
    const name = PLATFORM[p.platform] ?? p.platform;
    if (!p.place) parts.push(`${name}: leave it empty`);
    else parts.push(`${name}: ${p.place.label.toLowerCase()}${p.place.example ? `, for example ${p.place.example}` : ""}`);
  }
  return parts.length ? `${parts.join(". ")}.` : "Where in the community to read.";
}

function RulesFields({ s, idBase }: { s?: Source; idBase: string }) {
  return (
    <>
      <fieldset className="flex flex-wrap gap-4 text-[0.8125rem]">
        <legend className="mb-1 font-medium">Its rules, as written there</legend>
        <label className="flex min-h-11 items-center gap-2 sm:min-h-0">
          <input type="checkbox" name="links_allowed" className="shrink-0" defaultChecked={s?.links_allowed ?? false} /> Links allowed
        </label>
        <label className="flex min-h-11 items-center gap-2 sm:min-h-0">
          <input type="checkbox" name="replies_welcome" className="shrink-0" defaultChecked={s?.replies_welcome ?? false} /> Brand replies
          welcome
        </label>
        <label className="flex min-h-11 items-center gap-2 sm:min-h-0">
          <input type="checkbox" name="ai_replies_allowed" className="shrink-0" defaultChecked={s?.ai_replies_allowed ?? false} /> AI-written
          replies allowed
        </label>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field id={`${idBase}-cap`} label="Most replies a day" hint="The brand posts no more than this there in a day, whoever approves.">
          <Input id={`${idBase}-cap`} name="daily_reply_cap" type="number" min={1} max={20} defaultValue={s?.daily_reply_cap ?? 3} />
        </Field>
        <Field id={`${idBase}-note`} label="Rules note (optional)">
          <Input id={`${idBase}-note`} name="note" maxLength={2000} defaultValue={s?.rules_note ?? ""} />
        </Field>
      </div>
    </>
  );
}

function ClaimPicker({ claims, chosen = [] }: { claims: Claim[]; chosen?: readonly string[] }) {
  if (claims.length === 0) return null;
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1 text-[0.8125rem] font-medium">Approved statements used</legend>
      <p className="text-[0.8125rem] text-fg-muted">Tick the ones that hold any price, percentage or other figure in the reply.</p>
      {claims.map((c) => (
        <label key={c.id} className="flex items-start gap-2 text-[0.8125rem]">
          <input type="checkbox" name="claim_ids" value={c.id} defaultChecked={chosen.includes(c.id)} />
          <span>{c.claim_text}</span>
        </label>
      ))}
    </fieldset>
  );
}

function group<T>(rows: T[], key: (row: T) => string): Map<string, T[]> {
  const out = new Map<string, T[]>();
  for (const row of rows) out.set(key(row), [...(out.get(key(row)) ?? []), row]);
  return out;
}

function SourceItem({ s, org, brand, canManage }: { s: Source; org: string; brand: string; canManage: boolean }) {
  return (
    <li>
      <Card className="flex flex-col gap-2" data-testid="source">
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <span className="font-medium">{s.name}</span>
          <span className="text-fg-muted">
            {PLATFORM[s.platform] ?? s.platform}
            {s.place ? ` · ${s.place}` : ""}
            {s.terms.length ? ` · ${s.terms.join(", ")}` : ""}
          </span>
          {s.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          {s.status === "paused" ? <Badge tone="neutral">Paused</Badge> : null}
        </div>
        <div className="flex flex-wrap gap-2 text-[0.8125rem]">
          <Badge tone={s.links_allowed ? "neutral" : "warning"}>{s.links_allowed ? "Links allowed" : "No links"}</Badge>
          <Badge tone={s.replies_welcome ? "success" : "warning"}>
            {s.replies_welcome ? "Brand replies welcome" : "Brand replies not welcome"}
          </Badge>
          <Badge tone={s.ai_replies_allowed ? "neutral" : "warning"}>
            {s.ai_replies_allowed ? "AI-written replies allowed" : "No AI-written replies"}
          </Badge>
          <Badge tone="neutral">At most {s.daily_reply_cap} a day</Badge>
        </div>
        {s.rules_note ? <p className="text-[0.8125rem] text-fg-muted">Rules: {s.rules_note}</p> : null}
        {canManage ? (
          <div className="flex flex-wrap items-start gap-2">
            {s.status === "active" ? (
              <ActionForm action={readSource.bind(null, org, brand, s.id)} submitLabel="Read now" variant="secondary" />
            ) : null}
            <ActionForm
              action={setSourceStatus.bind(null, org, brand, s.id, s.status === "active" ? "paused" : "active")}
              submitLabel={s.status === "active" ? "Pause" : "Resume"}
              variant="secondary"
            />
          </div>
        ) : null}
        {canManage ? (
          <Disclosure label="Change rules" openLabel="Hide rules">
            <ActionForm action={changeSource.bind(null, org, brand, s.id)} submitLabel="Save rules">
              <Field id={`terms-${s.id}`} label="Search terms" hint="Separated by commas.">
                <Input id={`terms-${s.id}`} name="terms" maxLength={1000} defaultValue={s.terms.join(", ")} />
              </Field>
              <RulesFields s={s} idBase={`rules-${s.id}`} />
            </ActionForm>
          </Disclosure>
        ) : null}
      </Card>
    </li>
  );
}

function ThreadItem({
  t,
  source,
  claims,
  notConnected,
  drafts,
  replies,
  numbers,
  me,
  base,
  org,
  brand,
  zone,
  canManage,
}: {
  t: Thread;
  source: Source | undefined;
  claims: Claim[];
  notConnected: boolean;
  drafts: Draft[];
  replies: Reply[];
  numbers: Map<string, Numbers>;
  me: string;
  base: string;
  org: string;
  brand: string;
  zone: string;
  canManage: boolean;
}) {
  const open = replies.find((r) => r.status !== "failed");
  const engagement = engagementLine(t.engagement);
  return (
    <li id={`thread-${t.id}`} className="scroll-mt-24 rounded-2xl target:ring-2 target:ring-accent data-[hashed=true]:ring-2 data-[hashed=true]:ring-accent">
      <Card className="flex flex-col gap-2" data-testid="thread">
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <Badge tone="accent">Score {t.relevance} of 100</Badge>
          <Badge tone={t.intent === "asking" ? "success" : "neutral"}>{INTENT[t.intent] ?? t.intent}</Badge>
          <span className="text-fg-muted">
            {source?.name ?? PLATFORM[t.platform]} · {t.author_handle} · {inZone(t.posted_at, zone)}
            {engagement ? ` · ${engagement}` : ""}
          </span>
          {t.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        {t.title ? <p className="font-medium">{t.title}</p> : null}
        {bodyAfterTitle(t.title, t.text) ? <p className="whitespace-pre-wrap wrap-anywhere text-[0.8125rem]">{t.text}</p> : null}
        <div className="flex flex-wrap gap-x-4 text-[0.8125rem] text-fg-muted">
          <span>Why: {matchLine(t.matched)}</span>
          <a className="text-accent hover:underline" href={t.url} target="_blank" rel="noreferrer">
            Open the thread
          </a>
          {t.page_note ? <span>{t.page_note}</span> : null}
        </div>
        {replies.map((r) => (
          <ReplyItem key={r.id} r={r} numbers={numbers.get(r.id)} org={org} brand={brand} zone={zone} canManage={canManage} />
        ))}
        {drafts
          .filter((d) => d.status === "draft")
          .map((d) => (
            <DraftItem
              key={d.id}
              d={d}
              org={org}
              brand={brand}
              team={`${base}/team`}
              accounts={`${base}/integrations`}
              platform={PLATFORM[t.platform] ?? t.platform}
              claims={claims}
              notConnected={notConnected}
              canEdit={canManage && !open}
              mine={!open && (d.created_by === me || d.edited_by === me)}
              canApprove={canManage && !open && d.created_by !== me && d.edited_by !== me}
              othersApprove={!canManage && !open}
            />
          ))}
        {canManage && t.status === "dismissed" ? (
          <ActionForm action={restoreThread.bind(null, org, brand, t.id)} submitLabel="Back to new" variant="secondary" />
        ) : canManage && !open ? (
          <div className="flex flex-col gap-2 border-t border-border pt-2">
            <ActionForm action={writeDraft.bind(null, org, brand, t.id)} submitLabel="Save draft" resetOnSuccess>
              <Field
                id={`draft-${t.id}`}
                label="Draft a reply"
                hint="Help first, and say in one sentence that you are with the brand. A teammate approves it."
              >
                <Textarea id={`draft-${t.id}`} name="text" rows={3} required />
              </Field>
              <ClaimPicker claims={claims} />
            </ActionForm>
            <ActionForm action={dismissThread.bind(null, org, brand, t.id)} submitLabel="Dismiss" variant="secondary" />
          </div>
        ) : null}
      </Card>
    </li>
  );
}

function DraftItem({
  d,
  org,
  brand,
  team,
  accounts,
  platform,
  claims,
  notConnected,
  canEdit,
  mine,
  canApprove,
  othersApprove,
}: {
  d: Draft;
  org: string;
  brand: string;
  team: string;
  accounts: string;
  platform: string;
  claims: Claim[];
  notConnected: boolean;
  canEdit: boolean;
  mine: boolean;
  canApprove: boolean;
  othersApprove: boolean;
}) {
  return (
    <div className="flex flex-col gap-1 border-l-2 border-border pl-3 text-[0.8125rem]" data-testid="draft">
      <span className="flex flex-wrap items-center gap-2">
        <Badge tone={d.qa_passed ? "success" : "danger"}>{d.qa_passed ? "Checks passed" : "Checks failed"}</Badge>
        <span className="text-fg-muted">Draft by {d.written_by === "agent" ? "the community writer (AI)" : "a person"}</span>
      </span>
      <span className="whitespace-pre-wrap wrap-anywhere">{d.text}</span>
      {d.qa.findings.length ? (
        <ul className="list-disc pl-5 text-danger" aria-label="What to fix">
          {d.qa.findings.map((f) => (
            <li key={f.check}>
              {CHECK[f.check] ?? f.check}: {f.detail}
            </li>
          ))}
        </ul>
      ) : null}
      {canApprove && d.qa_passed && notConnected ? (
        <span className="text-fg-muted" data-testid="not-connected">
          Replies here go out through your brand&apos;s {platform} account, which is not connected yet.{" "}
          <Link className="text-accent hover:underline" href={accounts}>
            Connect it under Connected accounts
          </Link>{" "}
          before you approve.
        </span>
      ) : null}
      {canApprove && d.qa_passed ? (
        <ActionForm action={approveDraft.bind(null, org, brand, d.id, randomUUID())} submitLabel="Approve">
          <input type="hidden" name="platform" value={platform} />
        </ActionForm>
      ) : null}
      {canEdit ? (
        <div className="flex flex-wrap items-start gap-2">
          <Disclosure label="Edit" openLabel="Hide edit">
            <ActionForm action={editDraft.bind(null, org, brand, d.id)} submitLabel="Save changes">
              <Field id={`edit-${d.id}`} label="Reply" hint="The checks run again when you save. Whoever edits it does not approve it.">
                <Textarea id={`edit-${d.id}`} name="text" rows={3} required defaultValue={d.text} />
              </Field>
              <ClaimPicker claims={claims} chosen={d.claim_ids} />
            </ActionForm>
          </Disclosure>
          <ActionForm action={discardDraft.bind(null, org, brand, d.id)} submitLabel="Discard" variant="secondary" />
        </div>
      ) : null}
      {mine && d.qa_passed ? (
        <span className="text-fg-muted" data-testid="own-draft">
          {POSTER_NOTE} You wrote this, so another one does. Thread drafts are not listed in Approvals: they are
          approved here.{" "}
          <Link className="text-accent hover:underline" href={team}>
            Invite one on Team
          </Link>
        </span>
      ) : othersApprove && d.qa_passed ? (
        <span className="text-fg-muted" data-testid="others-approve">
          {POSTER_NOTE} Your role cannot post it.
        </span>
      ) : null}
    </div>
  );
}

function ReplyItem({
  r,
  numbers,
  org,
  brand,
  zone,
  canManage,
}: {
  r: Reply;
  numbers: Numbers | undefined;
  org: string;
  brand: string;
  zone: string;
  canManage: boolean;
}) {
  const status = REPLY_STATUS[r.status] ?? { label: r.status, tone: "neutral" as Tone };
  return (
    <div className="flex flex-col gap-1 border-l-2 border-accent pl-3 text-[0.8125rem]" data-testid="external-reply">
      <span className="flex flex-wrap items-center gap-2">
        <Badge tone={status.tone}>{status.label}</Badge>
        <span className="text-fg-muted">{inZone(r.posted_at ?? r.created_at, zone)}</span>
        {r.url ? (
          <a className="text-accent hover:underline" href={r.url} target="_blank" rel="noreferrer">
            Open the reply
          </a>
        ) : null}
        {r.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
      </span>
      <span className="whitespace-pre-wrap wrap-anywhere">{r.text}</span>
      {r.reason ? <span className="text-fg-muted">{r.reason}</span> : null}
      {numbers ? <ReplyNumbers numbers={numbers} /> : null}
      {canManage && r.mode === "api" && (r.status === "queued" || r.status === "awaiting_approval" || r.status === "unknown") ? (
        <ActionForm action={postReply.bind(null, org, brand, r.id)} submitLabel="Post now" />
      ) : null}
      {canManage && r.status === "awaiting_person" ? (
        <ActionForm action={recordPosted.bind(null, org, brand, r.id)} submitLabel="I posted it">
          <Field id={`posted-${r.id}`} label="Link to your reply">
            <Input id={`posted-${r.id}`} name="url" type="url" required />
          </Field>
        </ActionForm>
      ) : null}
    </div>
  );
}

/** What became of a posted reply: each number in its envelope, or one plain reason when
 * none could be read (said once, not once per number). */
function ReplyNumbers({ numbers }: { numbers: Numbers }) {
  const read = numbers.values.filter((v) => v.status === "ok" && v.value !== null);
  if (read.length === 0) {
    const reasons = [...new Set(numbers.values.map((v) => v.reason).filter(Boolean))];
    return (
      <p className="text-fg-muted" aria-label="What became of it">
        No numbers for this reply{reasons.length ? `: ${reasons.join(" ")}` : "."}
      </p>
    );
  }
  return (
    <ul className="flex flex-wrap items-baseline gap-x-4 text-fg-muted" aria-label="What became of it">
      {numbers.values.map((v) => (
        <li key={v.kpi} className="inline-flex items-baseline gap-1">
          {NUMBER[v.kpi] ?? v.kpi}:{" "}
          <MetricValue
            value={v.value ?? null}
            status={v.status}
            unit={v.unit}
            currency={v.currency ?? null}
            classification={v.classification}
            reason={v.reason}
            provisional={v.provisional ?? false}
            realm={v.data_realm}
          />
        </li>
      ))}
      <li>
        {numbers.source ? `From ${accountName(numbers.source.name)}` : "No data source yet"}
        {numbers.as_of ? `, as of ${dayLabel(numbers.as_of)}` : ""}
      </li>
    </ul>
  );
}
