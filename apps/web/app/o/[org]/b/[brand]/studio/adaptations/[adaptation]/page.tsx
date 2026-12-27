import { Badge, Button, Card, Field, Input, PageHeader } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { SelfApproveTick } from "@/components/self-approve-form";
import { selfApprovedNote } from "@/lib/approvals";
import { DraftNotesPanel, NoteTarget } from "@/components/draft-notes";
import { PostPreview } from "@/components/post-preview";
import { QaPanel } from "@/components/qa-panel";
import { BackToDraft, WaitingForApprover } from "@/components/version-decision";
import { decisionNoteLabel, decisionNoteText } from "@/lib/qa-words";
import { teamOf, writtenBy } from "@/lib/team-names";
import { qaTeamOf } from "@/lib/qa-team";
import { MODE_DONE, MODES, fieldLabel } from "@/lib/adaptation";
import { api, data } from "@/lib/api";
import { placement } from "@/lib/calendar";
import { noteFields } from "@/lib/draft-notes";
import { FAILED_CHECKS_NOTE, latestVersionId, qaStanding, versionBadge, versionListBadge } from "@/lib/studio";
import { can, rightsIn } from "@/lib/roles";
import { listBadgeOf, standingsOf } from "@/lib/studio-standings";

import { moveAdaptation, reviseFailedAdaptation } from "../../actions";
import { PublishingPanel } from "../../publishing-panel";
import { SitePagePanel } from "../../site-page-panel";
import { TranslationsPanel } from "../../translations-panel";
import { WhatsAppTemplatePanel } from "../../whatsapp-template-panel";

export default async function AdaptationPage({
  params,
}: {
  params: Promise<{ org: string; brand: string; adaptation: string }>;
}) {
  const { org, brand, adaptation: adaptationId } = await params;
  const base = `/o/${org}/b/${brand}/studio`;
  const client = await api(`${base}/adaptations/${adaptationId}`);
  const path = { org_id: org, brand_id: brand };
  const adaptation = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}", {
      params: { path: { ...path, adaptation_id: adaptationId } },
    }),
  );
  const [reviews, siblings, brandRow, me, publications, accounts, noted] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/qa-reviews", {
        params: { path, query: { subject_type: "channel_adaptation", subject_id: adaptation.id } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", {
        params: { path, query: { brief_id: adaptation.brief_id, limit: 100 } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
        params: { path, query: { adaptation_id: adaptation.id } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publishing/accounts", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/draft-notes", {
        params: { path, query: { subject_type: "channel_adaptation", subject_id: adaptation.id } },
      })
      .then(data),
  ]);
  const notes = noted.notes;
  // The calendar's time, shown beside the publishing panel's empty "When" field (t5-12).
  const entry =
    adaptation.status === "approved"
      ? ((
          await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}", {
            params: { path: { ...path, entry_id: adaptation.calendar_entry_id } },
          })
        ).data ?? null)
      : null;
  // Other languages and markets of approved content (backlog H.6.4, L.3).
  const [translations, brandLanguages, markets, aiDrafts] =
    adaptation.status === "approved"
      ? await Promise.all([
          client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/translations", {
              params: { path: { ...path, adaptation_id: adaptation.id } },
            })
            .then(data),
          client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/languages", { params: { path } }).then(data),
          client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/markets", { params: { path } }).then(data),
          client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/translation-drafts", {
              params: { path: { ...path, adaptation_id: adaptation.id } },
            })
            .then(data),
        ])
      : [[], null, [], { ai_can_draft: false, runs: [] }];
  const openNotes = notes.filter((n) => n.status === "open").length;
  const rights = rightsIn(me, org);
  // Website content becomes a page of the brand's site, not a post (backlog 6.4.1).
  const onSite = adaptation.channel === "website";
  const [pages, sites] = onSite
    ? await Promise.all([
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/site-changes", {
            params: { path: { ...path, adaptation_id: adaptation.id } },
          })
          .then(data),
        client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites", { params: { path } }).then(data),
      ])
    : [[], []];
  // A WhatsApp broadcast is sent as a template Meta approved (backlog 6.6.1).
  const broadcast = adaptation.channel === "whatsapp" && adaptation.format === "broadcast";
  const templates = broadcast
    ? await client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-templates", {
          params: { path, query: { adaptation_id: adaptation.id } },
        })
        .then(data)
    : [];
  const metrics = Object.fromEntries(
    await Promise.all(
      publications
        .filter((p) => p.status === "published")
        .map(async (p) => [
          p.id,
          data(
            await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/metrics", {
              params: { path: { ...path, publication_id: p.id } },
            }),
          ),
        ]),
    ),
  );
  // Posts published by API can be edited or deleted (backlog 5.3.3): what can be asked now,
  // and the newest change.
  const changes = Object.fromEntries(
    await Promise.all(
      publications
        .filter((p) => p.mode === "api" && (p.status === "published" || p.status === "deleted"))
        .map(async (p) => {
          const at = { params: { path: { ...path, publication_id: p.id } } };
          const [can, listed] = await Promise.all([
            p.status === "published"
              ? client
                  .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/changeable", at)
                  .then(data)
              : Promise.resolve(null),
            client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/changes", at).then(data),
          ]);
          return [p.id, { can, latest: listed[0] ?? null }] as const;
        }),
    ),
  );
  const versions = siblings.filter((a) => a.channel === adaptation.channel && a.format === adaptation.format);
  const open = versions.find((v) => v.status === "draft" || v.status === "in_qa");
  // Every other version in QA reads as its own page reads it (not "Being checked").
  const versionStandings = await standingsOf(client, org, brand, "channel_adaptation", versions.filter((v) => v.id !== adaptation.id));
  const versionOf = Object.fromEntries(versions.map((v) => [v.id, v.version]));
  // Posts still showing an older version: this version can be sent to them as an edit.
  const olderLive =
    adaptation.status === "approved"
      ? (
          await Promise.all(
            versions
              .filter((v) => v.version < adaptation.version && v.status === "superseded")
              .map(async (v) =>
                (
                  await client
                    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
                      params: { path, query: { adaptation_id: v.id, status: "published" } },
                    })
                    .then(data)
                ).map((p) => ({ id: p.id, adaptation_id: v.id, version: v.version })),
              ),
          )
        ).flat()
      : [];
  const move = (status: "draft" | "in_qa" | "approved" | "rejected") =>
    moveAdaptation.bind(null, org, brand, adaptation.id, status);
  const revise = `${base}/content/${adaptation.master_content_id}/adapt?from=${adaptation.id}`;
  const copy = Object.entries(adaptation.copy as Record<string, string | string[]>);
  const canWrite = can(rights, "creative.write");
  const canApprove = can(rights, "content.approve");
  const [qaTeam, people] = await Promise.all([
    qaTeamOf(client, org, brand, "channel_adaptation", adaptation.id),
    teamOf(client, org, brand, me.id),
  ]);
  // The writer, or whoever sent it to QA, does not decide on it (ADR-030), unless nobody
  // else can and they tick that they approve their own work.
  const yours = adaptation.author_user_id === me.id || adaptation.submitted_by_id === me.id;
  const noting = (adaptation.status === "draft" || adaptation.status === "in_qa") && (canWrite || canApprove);
  const standing = qaStanding(reviews);
  const badge = versionBadge(adaptation.status, standing);
  const listBadge = versionListBadge(adaptation.status, standing);
  const failed = adaptation.status === "in_qa" && standing === "failed";
  // Writing actions for those who write, deciding for those who approve; a viewer reads only.
  const actsHere =
    (adaptation.status === "draft" && canWrite) || (adaptation.status === "in_qa" && (canWrite || canApprove));
  const text = (field: string, value: string) => <NoteTarget field={field} text={value} notes={notes} enabled={noting} />;
  // How it was made from the main version, said as something done ("Converted to another form").
  const mode = MODE_DONE[adaptation.mode] ?? MODES.find((m) => m.value === adaptation.mode)?.label ?? adaptation.mode;
  return (
    <>
      <PageHeader
        title={`${placement(adaptation)}, version ${adaptation.version}`}
        description={`${mode} · written by ${writtenBy(adaptation, "the AI social media writer", people.names)}`}
        actions={
          <Badge tone={badge.tone}>{badge.label}</Badge>
        }
      />
      <p className="mb-4 text-[0.8125rem]">
        <BackLink className="text-accent hover:underline" href={`${base}/content/${adaptation.master_content_id}`}>
          Main version
        </BackLink>
      </p>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3" data-testid="adaptation-detail">
            {adaptation.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
            {copy.length === 0 ? <p className="text-fg-muted">No copy.</p> : null}
            {copy.map(([field, value]) => (
              <section key={field}>
                <h2 className="text-[0.8125rem] font-medium text-fg-muted">{fieldLabel(field)}</h2>
                {Array.isArray(value) ? (
                  <ol className="list-decimal pl-5">
                    {value.map((v, i) => (
                      <li key={i}>{text(`${field}[${i}]`, v)}</li>
                    ))}
                  </ol>
                ) : (
                  <p>{text(field, value)}</p>
                )}
              </section>
            ))}
            {adaptation.decision_note ? (
              <p className="text-[0.8125rem]">
                <span className="font-medium">{decisionNoteLabel(adaptation.decision_note)}:</span> {decisionNoteText(adaptation.decision_note)}
              </p>
            ) : null}
          </Card>
          <DraftNotesPanel
            names={people.names}
            where={[org, brand, "channel_adaptation", adaptation.id]}
            status={adaptation.status}
            notes={notes}
            fields={noteFields("channel_adaptation", adaptation.copy as Record<string, string | string[]>)}
            versionOf={versionOf}
            me={me.id}
            canWrite={canWrite}
            canApprove={canApprove}
            aiCanHandle={noted.ai_can_handle}
            runs={noted.runs.filter((r) => r.version_id === adaptation.id && (openNotes > 0 || r.status === "requested" || r.status === "working"))}
          />
          <PostPreview
            brandName={brandRow.name}
            channel={adaptation.channel}
            format={adaptation.format}
            copy={adaptation.copy as Record<string, string | string[]>}
            media={adaptation.asset_version_ids.map((id) => `/o/${org}/b/${brand}/assets/versions/${id}/file`)}
          />
          {adaptation.asset_version_ids.length ? (
            <Card className="flex flex-col gap-3">
              <h2 className="font-medium">Pictures and videos, in order</h2>
              <ol className="grid grid-cols-2 gap-3 md:grid-cols-4">
                {adaptation.asset_version_ids.map((id, i) => (
                  <li key={id} className="flex flex-col gap-1 text-[0.75rem]">
                    <span className="text-fg-muted">#{i + 1}</span>
                    <span className="relative block aspect-square overflow-hidden rounded bg-surface-muted">
                      <Image
                        src={`/o/${org}/b/${brand}/assets/versions/${id}/file`}
                        alt={`Media ${i + 1}`}
                        fill
                        unoptimized
                        sizes="200px"
                        className="object-contain"
                      />
                    </span>
                  </li>
                ))}
              </ol>
            </Card>
          ) : null}
          {/* The checks and other languages are wide: in the main column, so it is not left
              empty beside a tall side column. */}
          <QaPanel
            names={people.names}
            reviews={reviews}
            timeZone={brandRow.timezone}
            run={qaTeam.run}
            teamOn={qaTeam.teamOn}
            where={{
              org,
              brand,
              subject: "channel_adaptation",
              version: adaptation.id,
              open: adaptation.status === "draft" || adaptation.status === "in_qa",
              canWrite,
              canAsk: canWrite || canApprove,
            }}
          />
          {adaptation.status === "approved" ? (
            <TranslationsPanel
              org={org}
              brand={brand}
              adaptation={{ id: adaptation.id, copy: adaptation.copy as Record<string, string | string[]> }}
              translations={translations}
              languages={brandLanguages?.languages ?? []}
              mainLanguage={brandLanguages?.main_language ?? null}
              markets={markets}
              aiDrafts={aiDrafts}
              canWrite={canWrite}
              canApprove={canApprove}
            />
          ) : null}
        </div>
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3">
            <h2 className="font-medium">Decision</h2>
            {!actsHere && (adaptation.status === "draft" || adaptation.status === "in_qa") ? (
              <p className="text-[0.8125rem] text-fg-muted">You can read this. People who write or approve content act on it.</p>
            ) : null}
            {adaptation.status === "draft" && canWrite ? (
              <>
                <ActionForm action={move("in_qa")} submitLabel="Send for checks">
                  <p className="text-[0.8125rem] text-fg-muted">
                    The checks look at the format&apos;s limits, the pictures and the right to use them, approved statements and small print at once.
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
                action={reviseFailedAdaptation.bind(null, org, brand, adaptation.id, adaptation.master_content_id)}
                submitLabel="Edit as a new version"
                pendingLabel="Opening…"
                variant="secondary"
              />
            ) : null}
            {adaptation.status === "in_qa" && (canWrite || canApprove) ? (
              <>
                {canApprove && yours && !failed && !adaptation.you_may_self_approve ? (
                  <WaitingForApprover approvers={people.otherApprovers} what="version" />
                ) : null}
                {canApprove && !failed && (!yours || adaptation.you_may_self_approve) ? (
                  <ActionForm action={move("approved")} submitLabel="Approve channel version">
                    <Field id="approve-note" label="Note (optional)">
                      <Input id="approve-note" name="note" maxLength={2000} />
                    </Field>
                    {adaptation.you_may_self_approve ? <SelfApproveTick id="self-approve" drafted={adaptation.author_type === "agent"} /> : null}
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
            {adaptation.status === "approved" ? (
              <p className="text-[0.8125rem] text-fg-muted">
                Approved for this channel.{adaptation.self_approved ? ` ${selfApprovedNote(adaptation.decided_by_id, me.id, people.names)}` : ""}
              </p>
            ) : null}
            {(adaptation.status === "approved" || adaptation.status === "rejected") && !open && canWrite ? (
              <div>
                <Button asChild variant="secondary">
                  <Link href={revise}>Start a new version</Link>
                </Button>
              </div>
            ) : null}
            {adaptation.status === "superseded" && adaptation.superseded_by_id ? (
              <Link
                className="text-[0.8125rem] text-accent hover:underline"
                href={`${base}/adaptations/${latestVersionId(versions, adaptation.superseded_by_id)}`}
              >
                Open the latest version
              </Link>
            ) : null}
          </Card>
          {onSite ? (
            <SitePagePanel
              org={org}
              brand={brand}
              adaptation={adaptation}
              changes={pages}
              sites={sites}
              canWrite={can(rights, "creative.write")}
              timeZone={brandRow.timezone}
            />
          ) : adaptation.status === "approved" || publications.length || olderLive.length ? (
            <PublishingPanel
              org={org}
              brand={brand}
              adaptation={adaptation}
              publications={publications}
              accounts={accounts}
              metrics={metrics}
              changes={changes}
              versionOf={versionOf}
              olderLive={olderLive}
              timeZone={brandRow.timezone}
              calendarAt={entry?.planned_at ?? null}
              canPublish={can(rights, "actions.execute")}
            />
          ) : null}
          {broadcast ? (
            <WhatsAppTemplatePanel
              org={org}
              brand={brand}
              adaptation={adaptation}
              templates={templates}
              canSubmit={can(rights, "actions.execute")}
            />
          ) : null}
          {versions.length > 1 ? (
            <Card>
              <h2 className="mb-2 font-medium">Versions</h2>
              <ul className="flex flex-col gap-1 text-[0.8125rem]">
                {versions.map((v) => (
                  <li key={v.id} className="flex items-center justify-between gap-2">
                    {v.id === adaptation.id ? (
                      <span className="font-medium">Version {v.version}</span>
                    ) : (
                      <Link className="text-accent hover:underline" href={`${base}/adaptations/${v.id}`}>
                        Version {v.version}
                      </Link>
                    )}
                    {v.id === adaptation.id ? (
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
