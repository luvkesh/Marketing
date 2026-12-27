import { Badge, Button, Card, Disclosure, Field, Input, PageHeader, Textarea } from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { PromptBox } from "@/components/prompt-box";
import { SelfApproveTick } from "@/components/self-approve-form";
import { selfApprovedNote } from "@/lib/approvals";
import { kpiName } from "@/lib/kpi-names";
import { can, rightsIn } from "@/lib/roles";
import { GlossaryTerm } from "@/components/glossary-term";
import { PollRefresh } from "@/components/poll-refresh";
import { QaPanel } from "@/components/qa-panel";
import { BackToDraft, WaitingForApprover } from "@/components/version-decision";
import { decisionNoteLabel, decisionNoteText } from "@/lib/qa-words";
import { teamOf } from "@/lib/team-names";
import { api, data } from "@/lib/api";
import { recordMetadata } from "@/lib/record-title";
import { brandTimeZone } from "@/lib/brand-time";
import { placement, when } from "@/lib/calendar";
import { isOpen } from "@/lib/campaigns";
import { dayLabel } from "@/lib/periods";
import {
  BRIEF_FAILED_CHECKS_NOTE,
  BRIEF_TONE,
  PRODUCTION_LABEL,
  PRODUCTION_TONE,
  STATUS_LABEL,
  qaStanding,
  versionBadge, latestVersionId } from "@/lib/studio";
import { standingsOf } from "@/lib/studio-standings";
import { dateTime } from "@/lib/when";

import { askCopywriter, editBrief, moveBrief, newBriefVersion } from "../../actions";

const WORKING = new Set(["requested", "writing", "reviewing"]);

/** The tab names the brief by its topic ("Monsoon getaways · Studio"). */
export async function generateMetadata({ params }: { params: Promise<{ org: string; brand: string; brief: string }> }) {
  const { org, brand, brief } = await params;
  const client = await api(`/o/${org}/b/${brand}/studio/briefs/${brief}`);
  const r = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}", {
    params: { path: { org_id: org, brand_id: brand, brief_id: brief } },
  });
  return recordMetadata(r.data?.topic, "studio");
}

export default async function BriefPage({ params }: { params: Promise<{ org: string; brand: string; brief: string }> }) {
  const { org, brand, brief: briefId } = await params;
  const base = `/o/${org}/b/${brand}/studio`;
  const client = await api(`${base}/briefs/${briefId}`);
  const path = { org_id: org, brand_id: brand };
  // Reads at once; only the brief's history waits, for the brief's calendar entry.
  const loadBrief = client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}", {
      params: { path: { ...path, brief_id: briefId } },
    })
    .then((r) => data(r));
  const [timeZone, brief, reviews, history, allClaims, masters, productions, kpis, me, inspirations, entry, objectives] = await Promise.all([
    brandTimeZone(org, brand),
    loadBrief,
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/qa-reviews", {
        params: { path, query: { subject_type: "content_brief", subject_id: briefId } },
      })
      .then((r) => data(r)),
    loadBrief.then((b) =>
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", {
          params: { path, query: { calendar_entry_id: b.calendar_entry_id, limit: 50 } },
        })
        .then((r) => data(r)),
    ),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content", {
        params: { path, query: { brief_id: briefId, limit: 50 } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/content-productions", {
        params: { path, query: { brief_id: briefId, limit: 10 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", { params: { path } }).then((r) => data(r)),
    // The post's calendar entry and goal, for its day and time and the way back to it. Both
    // are context only: the brief still shows when either cannot be read.
    loadBrief.then((b) =>
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}", {
          params: { path: { ...path, entry_id: b.calendar_entry_id } },
        })
        .then((r) => r.data ?? null)
        .catch(() => null),
    ),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } })
      .then((r) => r.data ?? [])
      .catch(() => []),
  ]);
  // Writers edit and send; approvers decide. Each sees only the controls they can use.
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "creative.write");
  const canApprove = can(rights, "content.approve");
  const people = await teamOf(client, org, brand, me.id);
  // The person who wrote or sent the brief (an AI-drafted one is sent in their name) does not
  // decide on it (ADR-030), unless nobody else can and they tick that they approve it.
  const yours = brief.created_by_id === me.id || brief.submitted_by_id === me.id;
  const claims = allClaims.filter((c) => c.status === "approved");
  // The number is named as the calendar and the goal name it (lib/kpi-names), not by its
  // registry name.
  const tracked = kpiName(brief.kpi_key, kpis.find((k) => k.key === brief.kpi_key)?.name);
  const goal = objectives.find((o) => o.id === brief.objective_id);
  // The campaign the post is part of, named with the way to it (context only, r1-N7).
  const campaign = entry?.campaign_id
    ? await client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}", {
          params: { path: { ...path, campaign_id: entry.campaign_id } },
        })
        .then((r) => r.data ?? null)
        .catch(() => null)
    : null;
  const entryHref = `/o/${org}/b/${brand}/calendar/${brief.calendar_entry_id}`;
  // The newest approved main version: once there is one, the brief's work is done.
  const approvedMaster = masters.find((m) => m.status === "approved");
  const open = masters.find((m) => m.status === "draft" || m.status === "in_qa");
  // A version in QA reads as the version page reads it: "Did not pass the checks" once its
  // newest checks failed, not "Being checked" (versionBadge, lib/studio.ts).
  const standings = await standingsOf(client, org, brand, "master_content", masters);
  const badgeOf = (m: { id: string; status: string }) => versionBadge(m.status, standings.get(m.id) ?? "pending");
  const openFailed = open?.status === "in_qa" && standings.get(open.id) === "failed";
  const working = productions.some((p) => WORKING.has(p.status));
  // A brief in review that did not pass its checks cannot be approved (the API answers
  // `qa_not_passed`): the page says so and shows what the checks found, instead of offering
  // an Approve button that can only refuse.
  const failed = brief.status === "in_review" && qaStanding(reviews) === "failed";
  const move = (status: "draft" | "in_review" | "approved" | "rejected") =>
    moveBrief.bind(null, org, brand, brief.id, status);
  return (
    <>
      <PageHeader
        title={brief.topic}
        description={`Brief, version ${brief.version} · ${placement(brief)}${entry ? ` · ${when(entry)}` : ""} · tracks ${tracked}${brief.due_on ? ` · due ${dayLabel(brief.due_on)}` : ""}`}
        actions={
          failed ? (
            <Badge tone="danger">Did not pass the checks</Badge>
          ) : (
            <Badge tone={BRIEF_TONE[brief.status] ?? "neutral"}>{STATUS_LABEL[brief.status] ?? brief.status}</Badge>
          )
        }
      />
      <p className="mb-4 flex flex-wrap gap-4 text-[0.8125rem]">
        <BackLink className="text-accent hover:underline" href={base}>
          Studio
        </BackLink>
        <Link className="text-accent hover:underline" href={entryHref} data-testid="brief-entry-link">
          Its calendar entry
        </Link>
      </p>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3" data-testid="brief-detail">
            {brief.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
            <dl className="grid gap-x-3 gap-y-1 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
              <dt className="text-fg-muted">Goal</dt>
              <dd>{goal?.name ?? "Unknown"}</dd>
              <dt className="text-fg-muted">
                <GlossaryTerm id="kpi">Number to track</GlossaryTerm>
              </dt>
              <dd>{tracked}</dd>
              {campaign ? (
                <>
                  <dt className="text-fg-muted">Campaign</dt>
                  <dd>
                    <Link
                      className="text-accent hover:underline"
                      href={`/o/${org}/b/${brand}/campaigns${isOpen(campaign) ? "" : "?view=finished"}#campaign-${campaign.id}`}
                      data-testid="brief-campaign"
                    >
                      {campaign.name}
                    </Link>
                  </dd>
                </>
              ) : null}
              <dt className="text-fg-muted">Goes out</dt>
              <dd>
                <Link className="text-accent hover:underline" href={entryHref}>
                  {entry ? when(entry) : "Open the calendar entry"}
                </Link>
              </dd>
            </dl>
            <section>
              <h2 className="text-[0.8125rem] font-medium text-fg-muted">Key messages</h2>
              {brief.key_messages.length ? (
                <ul className="list-disc pl-5">
                  {brief.key_messages.map((m, i) => (
                    <li key={i}>{m}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-fg-muted">None yet.</p>
              )}
            </section>
            <section>
              <h2 className="text-[0.8125rem] font-medium text-fg-muted">
                Approved statements it may use
              </h2>
              {brief.claims.length ? (
                <ul className="list-disc pl-5">
                  {brief.claims.map((c) => (
                    <li key={c.id}>
                      {c.claim_text}
                      {c.valid_to ? <span className="text-fg-muted"> (valid to {dayLabel(c.valid_to)})</span> : null}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-fg-muted">None: the content states no facts about the business.</p>
              )}
            </section>
            {brief.inspiration_ids.length ? (
              <section>
                <h2 className="text-[0.8125rem] font-medium text-fg-muted">Inspirations it must cover</h2>
                <ul className="list-disc pl-5">
                  {brief.inspiration_ids.map((id) => {
                    const i = inspirations.find((x) => x.id === id);
                    // The note is left out when it only repeats the title.
                    const note = i?.note && i.note.trim() !== i.title.trim() ? `: ${i.note}` : "";
                    return <li key={id}>{i ? `${i.title} (${i.source_label})${note}` : "An inspiration since taken off the list"}</li>;
                  })}
                </ul>
              </section>
            ) : null}
            {brief.cta ? (
              <p>
                <span className="text-[0.8125rem] font-medium text-fg-muted">What readers should do:</span> {brief.cta}
              </p>
            ) : null}
            {brief.notes ? <p className="whitespace-pre-line text-[0.8125rem]">{brief.notes}</p> : null}
            {brief.decision_note ? (
              <p className="text-[0.8125rem]">
                <span className="font-medium">{decisionNoteLabel(brief.decision_note)}:</span> {decisionNoteText(brief.decision_note)}
              </p>
            ) : null}
          </Card>
          {canWrite && brief.status === "draft" ? (
            <Card>
              <h2 className="mb-4 font-medium">Edit the brief</h2>
              <ActionForm action={editBrief.bind(null, org, brand, brief.id)} submitLabel="Save brief">
                <Field id="topic" label="Topic">
                  <Input
                    id="topic"
                    name="topic"
                    defaultValue={brief.topic}
                    maxLength={300}
                    required
                    pattern=".*\S.*"
                    title="Give the brief a topic."
                  />
                </Field>
                <Field id="key-messages" label="Key messages" hint="One per line. At least one is needed before the brief goes for review.">
                  <Textarea id="key-messages" name="key_messages" rows={4} defaultValue={brief.key_messages.join("\n")} />
                </Field>
                <fieldset className="flex flex-col gap-1.5">
                  <legend className="mb-1 text-[0.8125rem] font-medium">Approved statements it may use</legend>
                  {claims.length === 0 ? (
                    <p className="text-[0.8125rem] text-fg-muted">There are no approved statements yet.</p>
                  ) : (
                    claims.map((c) => (
                      <label key={c.id} className="flex items-start gap-2 text-[0.8125rem]">
                        <input type="checkbox" name="claim_ids" value={c.id} defaultChecked={brief.claim_ids.includes(c.id)} />
                        <span>{c.claim_text}</span>
                      </label>
                    ))
                  )}
                </fieldset>
                <Field id="cta" label="What readers should do" hint="A call to action, such as Book now.">
                  <Input id="cta" name="cta" defaultValue={brief.cta ?? ""} maxLength={200} />
                </Field>
                <Disclosure label="Due date and notes" openLabel="Hide due date and notes" keepMounted>
                  <div className="mt-3 flex flex-col gap-4">
                    <Field id="due-on" label="Due on" hint="On or before the planned day.">
                      <Input id="due-on" name="due_on" type="date" defaultValue={brief.due_on ?? ""} />
                    </Field>
                    <PromptBox
                      purpose="post"
                      id="notes"
                      name="notes"
                      label="Notes for the AI writer"
                      rows={3}
                      defaultValue={brief.notes ?? ""}
                      maxLength={4000}
                    />
                  </div>
                </Disclosure>
              </ActionForm>
            </Card>
          ) : null}
          {brief.status === "approved" || masters.length ? (
            <Card className="flex flex-col gap-3" data-testid="master-content">
              {working ? <PollRefresh seconds={5} /> : null}
              <h2 className="font-medium">
                <GlossaryTerm id="master_content" />
              </h2>
              {masters.length ? (
                <ul className="flex flex-col gap-1 text-[0.8125rem]">
                  {masters.map((m) => (
                    <li key={m.id} className="flex items-center justify-between gap-2">
                      <Link className="text-accent hover:underline" href={`${base}/content/${m.id}`}>
                        Main version {m.version}: {m.headline}
                      </Link>
                      <span className="flex items-center gap-2">
                        <span className="text-fg-muted">{m.author_type === "agent" ? "AI writer" : "A person"}</span>
                        <Badge tone={badgeOf(m).tone}>{badgeOf(m).label}</Badge>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[0.8125rem] text-fg-muted">None yet.</p>
              )}
              {canWrite && brief.status === "approved" && !open && !working ? (
                <div className="flex flex-wrap items-start gap-3">
                  <ActionForm
                    action={askCopywriter.bind(null, org, brand, brief.id)}
                    submitLabel="Ask the AI writer"
                    pendingLabel="Asking…"
                  />
                  <Button asChild variant="secondary">
                    <Link href={`${base}/briefs/${brief.id}/write${masters[0] ? `?from=${masters[0].id}` : ""}`}>
                      {masters.length ? "Write a new version yourself" : "Write it yourself"}
                    </Link>
                  </Button>
                </div>
              ) : null}
              {working ? (
                <p role="status" className="text-[0.8125rem]">
                  The AI copywriter is writing. Its version appears here once it passes the checks.
                </p>
              ) : null}
              {open ? (
                <p className="text-[0.8125rem] text-fg-muted">
                  {openFailed
                    ? `Main version ${open.version} did not pass the checks: open it and make a new version from it.`
                    : open.status === "in_qa" && standings.get(open.id) === "passed"
                      ? `Main version ${open.version} passed its checks and waits for approval. Decide on it before starting another.`
                      : `Main version ${open.version} is ${(STATUS_LABEL[open.status] ?? open.status).toLowerCase()}. Finish it before starting another.`}
                </p>
              ) : null}
              {productions.length ? (
                <section>
                  <h3 className="mb-1 text-[0.8125rem] font-medium text-fg-muted">Requests to the AI writer</h3>
                  <ul className="flex flex-col gap-1 text-[0.8125rem]">
                    {productions.map((p) => (
                      <li key={p.id} className="flex items-center justify-between gap-2" data-testid="production">
                        <span>
                          {dateTime(p.created_at, timeZone)}
                          {p.cycles ? ` · ${p.cycles} round${p.cycles > 1 ? "s" : ""} of edits` : ""}
                          {p.reason ? <span className="block text-fg-muted">{p.reason}</span> : null}
                        </span>
                        {/* A request the AI gave up on is settled once a main version is approved:
                            a person finished the work, so it no longer "needs a person". */}
                        {approvedMaster && (p.status === "escalated" || p.status === "failed") ? (
                          <Badge tone="neutral">A person took over</Badge>
                        ) : (
                          <Badge tone={PRODUCTION_TONE[p.status] ?? "neutral"}>{PRODUCTION_LABEL[p.status] ?? p.status}</Badge>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}
            </Card>
          ) : null}
          {/* The checks are wide: in the main column, so it is not left empty beside a tall
              Decision card. */}
          {reviews.length ? <QaPanel reviews={reviews} timeZone={timeZone} names={people.names} /> : null}
        </div>
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3">
            <h2 className="font-medium">Decision</h2>
            {!canWrite && !canApprove ? (
              <p className="text-[0.8125rem] text-fg-muted">Writers and approvers move a brief on.</p>
            ) : null}
            {canWrite && brief.status === "draft" ? (
              <ActionForm action={move("in_review")} submitLabel="Send for review">
                {brief.key_messages.length === 0 ? (
                  <p className="text-[0.8125rem]" data-testid="brief-needs-key-message">
                    Add at least one key message (Edit the brief) before you send it.
                  </p>
                ) : null}
                <p className="text-[0.8125rem] text-fg-muted">
                  {people.otherApprovers?.length === 0
                    ? "You are the only one who can approve it, so you approve it yourself with a tick."
                    : "Someone who can approve, and who did not write it, decides."}
                </p>
              </ActionForm>
            ) : null}
            {failed ? (
              <p className="text-[0.8125rem]" data-testid="brief-checks-failed">
                {BRIEF_FAILED_CHECKS_NOTE}{" "}
                <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/claims`}>
                  Approved statements
                </Link>
              </p>
            ) : null}
            {(canApprove || canWrite) && brief.status === "in_review" ? (
              <>
                {canApprove && yours && !failed && !brief.you_may_self_approve ? (
                  <WaitingForApprover approvers={people.otherApprovers} what="brief" />
                ) : null}
                {canApprove && !failed && (!yours || brief.you_may_self_approve) ? (
                <>
                <ActionForm action={move("approved")} submitLabel="Approve brief">
                  <Field id="approve-note" label="Note (optional)">
                    <Input id="approve-note" name="note" maxLength={2000} />
                  </Field>
                  {/* A brief is often made from the person's words by the Studio or the AI team, so the
                      tick says they checked it, not that they wrote it. */}
                  {brief.you_may_self_approve ? <SelfApproveTick id="self-approve" drafted /> : null}
                </ActionForm>
                {!yours ? (
                <ActionForm action={move("rejected")} submitLabel="Reject" variant="secondary">
                  <Field id="reject-note" label="Why">
                    <Input id="reject-note" name="note" maxLength={2000} required />
                  </Field>
                </ActionForm>
                ) : null}
                </>
                ) : null}
                <BackToDraft action={move("draft")} yours={yours} />
              </>
            ) : null}
            {brief.status === "approved" ? (
              <p className="text-[0.8125rem] text-fg-muted">
                {approvedMaster ? (
                  <>
                    Approved, and{" "}
                    <Link className="text-accent hover:underline" href={`${base}/content/${approvedMaster.id}`}>
                      main version {approvedMaster.version}
                    </Link>{" "}
                    is approved too. Make the channel versions from it.
                  </>
                ) : (
                  "Approved. The main version can be written now."
                )}
                {brief.self_approved ? ` ${selfApprovedNote(brief.decided_by_id, me.id, people.names)}` : ""}
              </p>
            ) : null}
            {canWrite && (brief.status === "rejected" || brief.status === "approved") ? (
              <ActionForm
                action={async () => {
                  "use server";
                  return newBriefVersion(org, brand, brief.calendar_entry_id, brief.id);
                }}
                submitLabel="Start a new version"
                variant="secondary"
              />
            ) : null}
            {brief.status === "superseded" && brief.superseded_by_id ? (
              <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/briefs/${latestVersionId(history, brief.superseded_by_id)}`}>
                Open the latest version
              </Link>
            ) : null}
          </Card>
          {history.length > 1 ? (
            <Card>
              <h2 className="mb-2 font-medium">Versions</h2>
              <ul className="flex flex-col gap-1 text-[0.8125rem]">
                {history.map((b) => (
                  <li key={b.id} className="flex items-center justify-between gap-2">
                    {b.id === brief.id ? (
                      <span className="font-medium">Version {b.version}</span>
                    ) : (
                      <Link className="text-accent hover:underline" href={`${base}/briefs/${b.id}`}>
                        Version {b.version}
                      </Link>
                    )}
                    <Badge tone={BRIEF_TONE[b.status] ?? "neutral"}>{STATUS_LABEL[b.status] ?? b.status}</Badge>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
        </div>
      </div>
    </>
  );
}
