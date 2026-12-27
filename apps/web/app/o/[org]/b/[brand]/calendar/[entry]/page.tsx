import { Badge, Card, Disclosure, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  actorLabel,
  channelLabel,
  type Entry,
  ENTRY_STATUS,
  entryMoves,
  fieldName,
  formatLabel,
  gatewayNote,
  placement,
  type Proposal,
  proposalAgent,
  proposedFields,
  PROPOSAL_STATUS,
  type Revision,
  revisionSummary,
  when,
} from "@/lib/calendar";
import { pageMark } from "@/lib/content-pages";
import { dayLabel } from "@/lib/periods";
import { can, rightsIn } from "@/lib/roles";
import { dateOnly } from "@/lib/when";

import { decideProposal, editEntry, moveEntry } from "../actions";
import { loadChoices, type Names } from "../choices";
import { EntryFields } from "../entry-fields";
import { EntryWork } from "./work";

export default async function CalendarEntryPage({
  params,
}: {
  params: Promise<{ org: string; brand: string; entry: string }>;
}) {
  const { org, brand, entry: id } = await params;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/calendar/${id}`;
  const path = { org_id: org, brand_id: brand, entry_id: id };
  const client = await api(returnTo);
  const [e, revisions, proposals, { choices, names }, pages, me, members, timeZone] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}/revisions", { params: { path } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-proposals", {
        params: { path: { org_id: org, brand_id: brand }, query: { entry_id: id } },
      })
      .then((r) => data(r, returnTo)),
    loadChoices(client, org, brand, returnTo),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/content-pages", {
        params: { path: { org_id: org, brand_id: brand }, query: { calendar_entry_id: id } },
      })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
    // Only to name who made each change: without it the history says "a person".
    client
      .GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: org } } })
      .then((r) => r.data ?? [])
      .catch(() => []),
    brandTimeZone(org, brand),
  ]);
  // What is being made for it (bugs t1-4, t2-7, t3-2, t4-6): its brief, versions and posts.
  const brandPath = { org_id: org, brand_id: brand };
  const day = e.planned_local.slice(0, 10);
  const [briefs, masters, posts] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", { params: { path: brandPath, query: { calendar_entry_id: id, limit: 200 } } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content", {
        params: { path: brandPath, query: { calendar_entry_id: id, limit: 200 } },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
        params: { path: brandPath, query: { calendar_from: day, calendar_to: day } },
      })
      .then((r) => data(r, returnTo).filter((p) => p.calendar_entry_id === id)),
  ]);
  const adaptations = (
    await Promise.all(
      briefs.map((b) =>
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", { params: { path: brandPath, query: { brief_id: b.id, limit: 200 } } })
          .then((r) => data(r, returnTo)),
      ),
    )
  ).flat();
  const hasWork = briefs.length > 0 || posts.length > 0;
  const canMake = e.status !== "cancelled" && can(rightsIn(me, org), "creative.write");
  const team = new Map(members.map((m) => [m.user_id, m.name || m.email]));
  const person = (userId: string) => (userId === me.id ? "you" : team.get(userId));
  const status = ENTRY_STATUS[e.status];
  const month = `${base}/calendar?date=${e.planned_local.slice(0, 10)}`;

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={month} className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-accent hover:underline">
          Back to the calendar
        </Link>
      </p>
      <PageHeader title={e.topic} description={`${when(e)} · ${placement(e)}`} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3">
            <div className="flex flex-wrap gap-1.5">
              <Badge tone={status.tone}>{status.label}</Badge>
              {e.data_realm !== "live" ? <Badge tone="warning">{e.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
              <Badge>Version {e.version}</Badge>
            </div>
            {e.brief ? <p className="max-w-prose whitespace-pre-line text-sm">{e.brief}</p> : null}
            <dl className="grid gap-x-3 gap-y-1 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
              <dt className="text-fg-muted">Goal</dt>
              <dd>{names.objective.get(e.objective_id) ?? "Unknown"}</dd>
              <dt className="text-fg-muted">
                <GlossaryTerm id="kpi">Number to track</GlossaryTerm>
              </dt>
              <dd>{names.kpi.get(e.kpi_key) ?? e.kpi_key}</dd>
              <dt className="text-fg-muted">Campaign</dt>
              <dd>{e.campaign_id ? (names.campaign.get(e.campaign_id) ?? "Unknown") : "None"}</dd>
              <dt className="text-fg-muted">
                <GlossaryTerm id="content_pillar">Main theme</GlossaryTerm>
              </dt>
              <dd>{e.pillar_key ? (names.pillar.get(e.pillar_key) ?? e.pillar_key) : "None"}</dd>
              <dt className="text-fg-muted">Customer group</dt>
              <dd>{e.audience_segment_id ? (names.audience.get(e.audience_segment_id) ?? "Unknown") : "None"}</dd>
              <dt className="text-fg-muted">Idea</dt>
              <dd>{e.opportunity_id ? (names.opportunity.get(e.opportunity_id) ?? "Unknown") : "None"}</dd>
            </dl>
            <div className="flex flex-wrap items-start gap-3">
              {entryMoves(e.status, hasWork).map((m) =>
                m.to === "cancelled" ? (
                  <Disclosure key={m.to} label="Cancel…" openLabel="Cancel…" className="w-full">
                    <ActionForm action={moveEntry.bind(null, org, brand, e.id, e.version, "cancelled")} submitLabel="Cancel entry" variant="secondary">
                      <Field id="cancel-reason" label="Why it is cancelled">
                        <Input id="cancel-reason" name="reason" required minLength={3} maxLength={1000} />
                      </Field>
                    </ActionForm>
                  </Disclosure>
                ) : (
                  <ActionForm
                    key={m.to}
                    action={moveEntry.bind(null, org, brand, e.id, e.version, m.to)}
                    submitLabel={m.label}
                    variant="secondary"
                    className="flex flex-col gap-2"
                  />
                ),
              )}
            </div>
          </Card>

          <EntryWork
            org={org}
            brand={brand}
            entryId={id}
            timezone={e.timezone}
            briefs={briefs}
            masters={masters}
            adaptations={adaptations}
            publications={posts}
            canMake={canMake}
          />

          {pages.length > 0 ? (
            <Card role="region" aria-labelledby="entry-pages" className="flex flex-col gap-2">
              <h2 id="entry-pages" className="font-medium">
                On the website
              </h2>
              <ul className="flex flex-col gap-1.5 text-[0.8125rem]" data-testid="entry-pages">
                {pages.map((pg) => {
                  const mark = pageMark(pg.status);
                  return (
                    <li key={pg.change_id} className="flex flex-wrap items-center gap-2">
                      <Link className="text-accent hover:underline" href={`${base}/website/${pg.site_id}/changes/${pg.change_id}`}>
                        {pg.path}
                      </Link>
                      {mark ? <Badge tone={mark.tone}>{mark.label}</Badge> : null}
                      {pg.status === "published" && pg.url ? (
                        <a className="text-accent hover:underline" href={pg.url} rel="noreferrer" target="_blank">
                          Open the page
                        </a>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            </Card>
          ) : null}

          {proposals.length > 0 ? (
            <section aria-labelledby="proposals" className="flex flex-col gap-3">
              <h2 id="proposals" className="font-medium">
                Changes the AI suggests
              </h2>
              <p className="max-w-prose text-[0.8125rem] text-fg-muted">
                The AI never changes the calendar without the app&apos;s safety checks. It may make a change itself only more
                than 48 hours ahead and when AI permissions allow it; otherwise you accept or reject it here.
              </p>
              <ol className="flex flex-col gap-2">
                {[...proposals]
                  .sort((a, b) => Number(b.status === "pending") - Number(a.status === "pending"))
                  .map((p) => (
                    <ProposalItem key={p.id} p={p} e={e} names={names} org={org} brand={brand} timeZone={timeZone} />
                  ))}
              </ol>
            </section>
          ) : null}

          <section aria-labelledby="history" className="flex flex-col gap-3">
            <h2 id="history" className="font-medium">
              History
            </h2>
            <Disclosure
              label={`Show every change (${revisions.length === 1 ? "1 version" : `${revisions.length} versions`})`}
              openLabel="Hide the history"
            >
              <ol className="flex flex-col gap-2">
                {[...revisions].reverse().map((r) => (
                  <RevisionItem key={r.id} r={r} names={names} person={person} timeZone={timeZone} />
                ))}
              </ol>
            </Disclosure>
          </section>
        </div>

        <div className="flex flex-col gap-6">
          {e.status === "cancelled" ? (
            <Card>
              <p className="text-sm text-fg-muted">A cancelled entry cannot be edited. Restore it as an idea first.</p>
            </Card>
          ) : (
            <Card role="region" aria-labelledby="edit-entry">
              <h2 id="edit-entry" className="mb-4 font-medium">
                Change this entry
              </h2>
              <ActionForm action={editEntry.bind(null, org, brand, e.id, e.version)} submitLabel="Save changes">
                <EntryFields idPrefix="edit" choices={choices} e={e} />
                <Field id="edit-reason" label="Why it changes" hint="Kept in the history.">
                  <Input id="edit-reason" name="reason" required minLength={3} maxLength={1000} />
                </Field>
              </ActionForm>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

/** A value of a revision snapshot in words. */
function shown(field: string, value: unknown, names: Names, timezone: string): string {
  if (value === null || value === undefined || value === "") return "none";
  const v = String(value);
  switch (field) {
    case "objective_id":
      return names.objective.get(v) ?? "a goal";
    case "kpi_key":
      return names.kpi.get(v) ?? v;
    case "campaign_id":
      return names.campaign.get(v) ?? "a campaign";
    case "pillar_key":
      return names.pillar.get(v) ?? v;
    case "audience_segment_id":
      return names.audience.get(v) ?? "a customer group";
    case "opportunity_id":
      return names.opportunity.get(v) ?? "an idea";
    case "planned_at": {
      const local = new Intl.DateTimeFormat("en-IN", {
        timeZone: timezone,
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
      }).format(new Date(v));
      return local;
    }
    case "planned_local":
      return `${dayLabel(v.slice(0, 10))}, ${v.slice(11, 16)}`;
    case "channel":
      return channelLabel(v);
    case "format":
      return formatLabel(v);
    case "status":
      return ENTRY_STATUS[v as keyof typeof ENTRY_STATUS]?.label ?? v;
    default:
      return v;
  }
}

const LABEL: Record<string, string> = {
  topic: "Topic",
  brief: "Brief",
  objective_id: "Goal",
  kpi_key: "Number to track",
  campaign_id: "Campaign",
  pillar_key: "Theme",
  audience_segment_id: "Customer group",
  opportunity_id: "Idea",
  channel: "Channel",
  format: "Format",
  planned_at: "Time",
  timezone: "Time zone",
};

function RevisionItem({
  r,
  names,
  person,
  timeZone,
}: {
  r: Revision;
  names: Names;
  person: (userId: string) => string | undefined;
  timeZone: string;
}) {
  const zone = String(r.after.timezone ?? "UTC");
  const zoneBefore = String(r.before?.timezone ?? zone);
  const fields = r.change === "edited" ? r.changed_fields.filter((f) => f in LABEL) : [];
  return (
    <li aria-label={`Version ${r.version}`} className="rounded-md border border-border p-3 text-[0.8125rem]">
      <p>
        <span className="font-medium">Version {r.version}</span> · {revisionSummary(r)} · by {actorLabel(r, person)} ·{" "}
        <span className="text-fg-muted">{dateOnly(r.created_at, timeZone)}</span>
      </p>
      {r.reason ? <p className="mt-1">Why: {r.reason}</p> : null}
      {fields.length > 0 && r.before ? (
        <ul className="mt-1 flex flex-col gap-0.5 text-fg-muted">
          {fields.map((f) => (
            <li key={f}>
              {LABEL[f]}: {shown(f, r.before?.[f], names, zoneBefore)} → {shown(f, r.after[f], names, zone)}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

function ProposalItem({
  p,
  e,
  names,
  org,
  brand,
  timeZone,
}: {
  p: Proposal;
  e: Entry;
  names: Names;
  org: string;
  brand: string;
  timeZone: string;
}) {
  const status = PROPOSAL_STATUS[p.status];
  const pending = p.status === "pending";
  const current: Record<string, unknown> = { ...e };
  return (
    <li>
      <article aria-label={`Suggestion: ${p.reason}`} className="rounded-md border border-border p-3 text-[0.8125rem]">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium">{proposalAgent(p.agent_ref)}</span>
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="text-fg-muted">{dateOnly(p.created_at, timeZone)}</span>
        </div>
        <p className="mt-1">Why: {p.reason}</p>
        <ul className="mt-1 flex flex-col gap-0.5">
          {proposedFields(p).map(([field, value]) => (
            <li key={field}>
              {fieldName(field)}:{" "}
              {pending ? `${shown(field, current[field], names, e.timezone)} → ` : ""}
              {shown(field, value, names, e.timezone)}
            </li>
          ))}
        </ul>
        <p className="mt-1 text-fg-muted">{gatewayNote(p)}</p>
        {p.decided_at ? (
          <p className="mt-1 text-fg-muted">
            {status.label} by a person on {dateOnly(p.decided_at, timeZone)}
            {p.note ? `: ${p.note}` : "."}
          </p>
        ) : null}
        {pending && p.outdated ? (
          <div className="mt-2">
            <InlineAlert tone="warning" title="The entry changed after this was proposed">
              It can only be rejected now. The AI can suggest it again on the current version.
            </InlineAlert>
          </div>
        ) : null}
        {pending ? (
          <div className="mt-3 flex flex-wrap items-start gap-3">
            {p.outdated ? null : (
              <ActionForm
                action={decideProposal.bind(null, org, brand, e.id, p.id, true)}
                submitLabel="Accept"
                className="flex flex-col gap-2"
              />
            )}
            <Disclosure label="Reject…" openLabel="Reject…" className="w-full">
              <ActionForm
                action={decideProposal.bind(null, org, brand, e.id, p.id, false)}
                submitLabel="Reject suggestion"
                variant="secondary"
              >
                <Field id={`reject-note-${p.id}`} label="Why (optional)" hint="The AI sees your reason.">
                  <Input id={`reject-note-${p.id}`} name="note" maxLength={1000} />
                </Field>
              </ActionForm>
            </Disclosure>
          </div>
        ) : null}
      </article>
    </li>
  );
}
