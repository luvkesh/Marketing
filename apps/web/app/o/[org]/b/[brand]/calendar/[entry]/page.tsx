import { Badge, Card, Field, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import {
  actorLabel,
  ENTRY_MOVES,
  ENTRY_STATUS,
  placement,
  type Revision,
  revisionSummary,
  when,
} from "@/lib/calendar";
import { dayLabel } from "@/lib/periods";

import { editEntry, moveEntry } from "../actions";
import { loadChoices, type Names } from "../choices";
import { EntryFields } from "../entry-fields";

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
  const [e, revisions, { choices, names }] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}/revisions", { params: { path } })
      .then((r) => data(r, returnTo)),
    loadChoices(client, org, brand, returnTo),
  ]);
  const status = ENTRY_STATUS[e.status];
  const month = `${base}/calendar?date=${e.planned_local.slice(0, 10)}`;

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={month} className="text-accent hover:underline">
          Back to the calendar
        </Link>
      </p>
      <PageHeader title={e.topic} description={`${when(e)} · ${placement(e)}`} />
      <div className="grid gap-6 xl:grid-cols-[1fr_24rem]">
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3">
            <div className="flex flex-wrap gap-1.5">
              <Badge tone={status.tone}>{status.label}</Badge>
              {e.data_realm !== "live" ? <Badge tone="warning">{e.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
              <Badge>Version {e.version}</Badge>
            </div>
            {e.brief ? <p className="max-w-prose whitespace-pre-line text-sm">{e.brief}</p> : null}
            <dl className="grid gap-x-3 gap-y-1 text-[13px] sm:grid-cols-[9rem_1fr]">
              <dt className="text-fg-muted">Objective</dt>
              <dd>{names.objective.get(e.objective_id) ?? "Unknown"}</dd>
              <dt className="text-fg-muted">KPI</dt>
              <dd>{names.kpi.get(e.kpi_key) ?? e.kpi_key}</dd>
              <dt className="text-fg-muted">Campaign</dt>
              <dd>{e.campaign_id ? (names.campaign.get(e.campaign_id) ?? "Unknown") : "None"}</dd>
              <dt className="text-fg-muted">Pillar</dt>
              <dd>{e.pillar_key ? (names.pillar.get(e.pillar_key) ?? e.pillar_key) : "None"}</dd>
              <dt className="text-fg-muted">Audience</dt>
              <dd>{e.audience_segment_id ? (names.audience.get(e.audience_segment_id) ?? "Unknown") : "None"}</dd>
              <dt className="text-fg-muted">Opportunity</dt>
              <dd>{e.opportunity_id ? (names.opportunity.get(e.opportunity_id) ?? "Unknown") : "None"}</dd>
            </dl>
            <div className="flex flex-wrap items-start gap-3">
              {ENTRY_MOVES[e.status].map((m) =>
                m.to === "cancelled" ? (
                  <details key={m.to} className="w-full">
                    <summary className="cursor-pointer text-[13px] text-accent">Cancel…</summary>
                    <div className="mt-3">
                      <ActionForm action={moveEntry.bind(null, org, brand, e.id, e.version, "cancelled")} submitLabel="Cancel entry" variant="secondary">
                        <Field id="cancel-reason" label="Why it is cancelled">
                          <Input id="cancel-reason" name="reason" required minLength={3} maxLength={1000} />
                        </Field>
                      </ActionForm>
                    </div>
                  </details>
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

          <section aria-labelledby="history" className="flex flex-col gap-3">
            <h2 id="history" className="font-medium">
              History
            </h2>
            <ol className="flex flex-col gap-2">
              {[...revisions].reverse().map((r) => (
                <RevisionItem key={r.id} r={r} names={names} />
              ))}
            </ol>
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
      return names.objective.get(v) ?? "an objective";
    case "kpi_key":
      return names.kpi.get(v) ?? v;
    case "campaign_id":
      return names.campaign.get(v) ?? "a campaign";
    case "pillar_key":
      return names.pillar.get(v) ?? v;
    case "audience_segment_id":
      return names.audience.get(v) ?? "an audience";
    case "opportunity_id":
      return names.opportunity.get(v) ?? "an opportunity";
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
    case "status":
      return ENTRY_STATUS[v as keyof typeof ENTRY_STATUS]?.label ?? v;
    default:
      return v;
  }
}

const LABEL: Record<string, string> = {
  topic: "Topic",
  brief: "Brief",
  objective_id: "Objective",
  kpi_key: "KPI",
  campaign_id: "Campaign",
  pillar_key: "Pillar",
  audience_segment_id: "Audience",
  opportunity_id: "Opportunity",
  channel: "Channel",
  format: "Format",
  planned_at: "Time",
  timezone: "Time zone",
};

function RevisionItem({ r, names }: { r: Revision; names: Names }) {
  const zone = String(r.after.timezone ?? "UTC");
  const zoneBefore = String(r.before?.timezone ?? zone);
  const fields = r.change === "edited" ? r.changed_fields.filter((f) => f in LABEL) : [];
  return (
    <li aria-label={`Version ${r.version}`} className="rounded-md border border-border p-3 text-[13px]">
      <p>
        <span className="font-medium">Version {r.version}</span> · {revisionSummary(r)} · by {actorLabel(r)} ·{" "}
        <span className="text-fg-muted">{dayLabel(r.created_at.slice(0, 10))}</span>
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
