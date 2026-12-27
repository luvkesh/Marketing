import { Badge, Button, Card, Field, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { SelfApproveTick } from "@/components/self-approve-form";
import { selfApprovedNote } from "@/lib/approvals";
import { DraftNotesPanel, NoteTarget } from "@/components/draft-notes";
import { GlossaryTerm } from "@/components/glossary-term";
import { QaPanel } from "@/components/qa-panel";
import { BackToDraft, WaitingForApprover } from "@/components/version-decision";
import { decisionNoteLabel, decisionNoteText } from "@/lib/qa-words";
import { teamOf, writtenBy } from "@/lib/team-names";
import { qaTeamOf } from "@/lib/qa-team";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { placement } from "@/lib/calendar";
import { noteFields } from "@/lib/draft-notes";
import { FAILED_CHECKS_NOTE, latestVersionId, qaStanding, versionBadge, versionListBadge } from "@/lib/studio";
import { can, rightsIn } from "@/lib/roles";
import { listBadgeOf, standingsOf } from "@/lib/studio-standings";

import { moveMaster, reviseFailedMaster } from "../../actions";

export default async function MasterContentPage({
  params,
}: {
  params: Promise<{ org: string; brand: string; master: string }>;
}) {
  const { org, brand, master: masterId } = await params;
  const base = `/o/${org}/b/${brand}/studio`;
  const client = await api(`${base}/content/${masterId}`);
  const path = { org_id: org, brand_id: brand };
  const master = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content/{master_id}", {
      params: { path: { ...path, master_id: masterId } },
    }),
  );
  const [brief, reviews, versions, adaptations, noted, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}", {
        params: { path: { ...path, brief_id: master.brief_id } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/qa-reviews", {
        params: { path, query: { subject_type: "master_content", subject_id: master.id } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content", {
        params: { path, query: { brief_id: master.brief_id, limit: 50 } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", {
        params: { path, query: { master_content_id: master.id, limit: 100 } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/draft-notes", {
        params: { path, query: { subject_type: "master_content", subject_id: master.id } },
      })
      .then(data),
    client.GET("/api/v1/me").then(data),
  ]);
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "creative.write");
  const canApprove = can(rights, "content.approve");
  const [qaTeam, people, versionStandings, adaptationStandings] = await Promise.all([
    qaTeamOf(client, org, brand, "master_content", master.id),
    teamOf(client, org, brand, me.id),
    // Every version and channel version in QA reads as its own page reads it.
    standingsOf(client, org, brand, "master_content", versions.filter((v) => v.id !== master.id)),
    standingsOf(client, org, brand, "channel_adaptation", adaptations),
  ]);
  // The writer, or whoever sent it to QA, does not decide on it (ADR-030), unless nobody
  // else can and they tick that they approve their own work.
  const yours = master.author_user_id === me.id || master.submitted_by_id === me.id;
  const notes = noted.notes;
  const noting = (master.status === "draft" || master.status === "in_qa") && (canWrite || canApprove);
  const openNotes = notes.filter((n) => n.status === "open").length;
  const fields = noteFields("master_content", {
    headline: master.headline,
    concept: master.concept,
    core_message: master.core_message,
    body: master.body,
    cta: master.cta,
  });
  const text = (field: "headline" | "concept" | "core_message" | "body" | "cta") => (
    <NoteTarget field={field} text={master[field] ?? ""} notes={notes} enabled={noting} />
  );
  const move = (status: "draft" | "in_qa" | "approved" | "rejected") =>
    moveMaster.bind(null, org, brand, master.id, status);
  const revise = `${base}/briefs/${master.brief_id}/write?from=${master.id}`;
  const open = versions.find((v) => v.status === "draft" || v.status === "in_qa");
  const standing = qaStanding(reviews);
  const badge = versionBadge(master.status, standing);
  const listBadge = versionListBadge(master.status, standing);
  const failed = master.status === "in_qa" && standing === "failed";
  // Writing actions for those who write (`creative.write`), deciding for those who approve
  // (`content.approve`); a viewer reads only (the API refuses the rest anyway).
  const actsHere =
    ((master.status === "draft" || ((master.status === "approved" || master.status === "rejected") && !open)) && canWrite) ||
    (master.status === "in_qa" && (canWrite || canApprove));
  return (
    <>
      <PageHeader
        title={master.headline}
        description={`Main version ${master.version} for "${brief.topic}" · written by ${writtenBy(master, "the AI writer", people.names)}`}
        actions={<Badge tone={badge.tone}>{badge.label}</Badge>}
      />
      <p className="mb-4 text-[0.8125rem]">
        <BackLink className="text-accent hover:underline" href={`${base}/briefs/${master.brief_id}`}>
          Brief
        </BackLink>
      </p>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3" data-testid="master-detail">
            {master.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
            <section>
              <h2 className="text-[0.8125rem] font-medium text-fg-muted">Headline</h2>
              <p data-testid="master-headline">{text("headline")}</p>
            </section>
            <section>
              <h2 className="text-[0.8125rem] font-medium text-fg-muted">The idea</h2>
              <p>{text("concept")}</p>
            </section>
            <section>
              <h2 className="text-[0.8125rem] font-medium text-fg-muted">Main message</h2>
              <p>{text("core_message")}</p>
            </section>
            <section>
              <h2 className="text-[0.8125rem] font-medium text-fg-muted">Text</h2>
              <p>{text("body")}</p>
            </section>
            {master.cta ? (
              <p>
                <span className="text-[0.8125rem] font-medium text-fg-muted">What readers should do:</span> {text("cta")}
              </p>
            ) : null}
            <section>
              <h2 className="text-[0.8125rem] font-medium text-fg-muted">Approved statements used</h2>
              {master.claims.length ? (
                <ul className="list-disc pl-5">
                  {master.claims.map((c) => (
                    <li key={c.id}>{c.claim_text}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-fg-muted">None.</p>
              )}
            </section>
            {master.decision_note ? (
              <p className="text-[0.8125rem]">
                <span className="font-medium">{decisionNoteLabel(master.decision_note)}:</span> {decisionNoteText(master.decision_note)}
              </p>
            ) : null}
          </Card>
          <DraftNotesPanel
            names={people.names}
            where={[org, brand, "master_content", master.id]}
            status={master.status}
            notes={notes}
            fields={fields}
            versionOf={Object.fromEntries(versions.map((v) => [v.id, v.version]))}
            me={me.id}
            canWrite={canWrite}
            canApprove={canApprove}
            aiCanHandle={noted.ai_can_handle}
            runs={noted.runs.filter((r) => r.version_id === master.id && (openNotes > 0 || r.status === "requested" || r.status === "working"))}
          />
          {master.status === "approved" || adaptations.length ? (
            <Card className="flex flex-col gap-3" data-testid="adaptations">
              <div className="flex items-center justify-between gap-2">
                <h2 className="font-medium">
                  <GlossaryTerm id="adaptation">Channel versions</GlossaryTerm>
                </h2>
                {master.status === "approved" && canWrite ? (
                  <Button asChild size="sm">
                    <Link href={`${base}/content/${master.id}/adapt`}>Make a channel version</Link>
                  </Button>
                ) : null}
              </div>
              {adaptations.length ? (
                <ul className="flex flex-col gap-1 text-[0.8125rem]">
                  {adaptations.map((a) => (
                    <li key={a.id} className="flex items-center justify-between gap-2" data-testid="adaptation">
                      <Link className="text-accent hover:underline" href={`${base}/adaptations/${a.id}`}>
                        {placement(a)}, version {a.version}
                      </Link>
                      <Badge tone={listBadgeOf(adaptationStandings, a).tone}>{listBadgeOf(adaptationStandings, a).label}</Badge>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[0.8125rem] text-fg-muted">None yet. Each channel and format gets its own text and pictures.</p>
              )}
            </Card>
          ) : null}
          {/* The checks are wide: in the main column, so it is not left empty beside a tall
              Decision card. */}
          <QaPanel
            names={people.names}
            reviews={reviews}
            timeZone={await brandTimeZone(org, brand)}
            run={qaTeam.run}
            teamOn={qaTeam.teamOn}
            where={{
              org,
              brand,
              subject: "master_content",
              version: master.id,
              open: master.status === "draft" || master.status === "in_qa",
              canWrite,
              canAsk: canWrite || canApprove,
            }}
          />
        </div>
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3">
            <h2 className="font-medium">Decision</h2>
            {!actsHere && (master.status === "draft" || master.status === "in_qa") ? (
              <p className="text-[0.8125rem] text-fg-muted">You can read this. People who write or approve content act on it.</p>
            ) : null}
            {master.status === "draft" && canWrite ? (
              <>
                <ActionForm action={move("in_qa")} submitLabel="Send for checks">
                  <p className="text-[0.8125rem] text-fg-muted">
                    The brand&apos;s checks run at once.{" "}
                    {people.otherApprovers?.length === 0
                      ? "You are the only one who can approve it, so you approve it yourself with a tick."
                      : "Someone who can approve, and who did not write it, decides."}
                  </p>
                </ActionForm>
                <div>
                  <Button asChild variant="secondary">
                    <Link href={revise}>Edit as a new version</Link>
                  </Button>
                </div>
              </>
            ) : null}
            {failed ? <p className="text-[0.8125rem] text-fg-muted">{FAILED_CHECKS_NOTE}</p> : null}
            {failed && canWrite ? (
              <ActionForm
                action={reviseFailedMaster.bind(null, org, brand, master.id, master.brief_id)}
                submitLabel="Edit as a new version"
                pendingLabel="Opening…"
                variant="secondary"
              />
            ) : null}
            {master.status === "in_qa" && (canWrite || canApprove) ? (
              <>
                {canApprove && yours && !failed && !master.you_may_self_approve ? (
                  <WaitingForApprover approvers={people.otherApprovers} what="version" />
                ) : null}
                {canApprove && !failed && (!yours || master.you_may_self_approve) ? (
                  <ActionForm action={move("approved")} submitLabel="Approve content">
                    <Field id="approve-note" label="Note (optional)">
                      <Input id="approve-note" name="note" maxLength={2000} />
                    </Field>
                    {master.you_may_self_approve ? <SelfApproveTick id="self-approve" drafted={master.author_type === "agent"} /> : null}
                  </ActionForm>
                ) : null}
                {canApprove && !yours ? (
                  <ActionForm action={move("rejected")} submitLabel="Reject" variant="secondary">
                    <Field id="reject-note" label="Why">
                      <Input id="reject-note" name="note" maxLength={2000} required />
                    </Field>
                  </ActionForm>
                ) : null}
                <BackToDraft
                  action={move("draft")}
                  yours={yours}
                  defaultNote={openNotes ? "Please look at the notes on this draft." : undefined}
                />
              </>
            ) : null}
            {master.status === "approved" ? (
              <p className="text-[0.8125rem] text-fg-muted">
                Approved. Channel versions can be made now.{master.self_approved ? ` ${selfApprovedNote(master.decided_by_id, me.id, people.names)}` : ""}
              </p>
            ) : null}
            {(master.status === "approved" || master.status === "rejected") && !open && canWrite ? (
              <div>
                <Button asChild variant="secondary">
                  <Link href={revise}>Start a new version</Link>
                </Button>
              </div>
            ) : null}
            {master.status === "superseded" && master.superseded_by_id ? (
              <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/content/${latestVersionId(versions, master.superseded_by_id)}`}>
                Open the latest version
              </Link>
            ) : null}
          </Card>
          {versions.length > 1 ? (
            <Card>
              <h2 className="mb-2 font-medium">Versions</h2>
              <ul className="flex flex-col gap-1 text-[0.8125rem]">
                {versions.map((v) => (
                  <li key={v.id} className="flex items-center justify-between gap-2">
                    {v.id === master.id ? (
                      <span className="font-medium">Version {v.version}</span>
                    ) : (
                      <Link className="text-accent hover:underline" href={`${base}/content/${v.id}`}>
                        Version {v.version}
                      </Link>
                    )}
                    {v.id === master.id ? (
                      <Badge tone={listBadge.tone}>{listBadge.label}</Badge>
                    ) : (
                      <Badge tone={listBadgeOf(versionStandings, v).tone}>{listBadgeOf(versionStandings, v).label}</Badge>
                    )}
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
