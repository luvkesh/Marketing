import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { ConfirmAction } from "@/components/confirm-action";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { behindLabel, datesText, dayText, EVENT_KINDS, firstPostSlot, kindLabel } from "@/lib/festivals";
import { can, rightsIn } from "@/lib/roles";

import { planEntry } from "../calendar/actions";
import { loadChoices } from "../calendar/choices";
import { EntryFields } from "../calendar/entry-fields";
import { addEvent, addStarter, changeEvent, removeEvent, restoreEvent } from "./actions";

type SeasonEvent = components["schemas"]["SeasonEventOut"];


/** Festivals and seasons (growth backlog EG.6): the dates the brand plans around, and for
 * the next 120 days when to plan, brief and publish (rule season-plan@3), with a way to add
 * a post for one to the calendar. */
export default async function Festivals({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/festivals`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand };
  const [me, upcoming, everything, starters, { choices }, timeZone] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/season-events/upcoming", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/season-events", { params: { path, query: { include_removed: true } } })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/season-events/starter-lists", { params: { path } }).then(data),
    loadChoices(client, org, brand, here),
    brandTimeZone(org, brand),
  ]);
  const events = everything.filter((e) => e.status === "active");
  const removed = everything.filter((e) => e.status === "removed");
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "planning.write");
  return (
    <>
      <PageHeader
        title="Festivals & seasons"
        description="Festivals, holidays, seasons and sales worth planning around, and when to start so nothing is rushed."
      />
      <Disclosure label="How the dates are worked out" openLabel="Hide how the dates are worked out" className="mb-4">
        <p className="max-w-2xl text-[0.8125rem] text-fg-muted">
          Each date says how many days ahead to plan. Planning starts that many days before, the brief should be ready half
          way (and by the first post), and the first post should go out a week before (the day before when you plan less than
          two weeks ahead). A post counts for a date when its topic or brief names it and its time has not passed (or it is
          ready). The
          starter lists are a beginning: festivals that follow the moon can move by a day and regional festivals differ by
          state, so change any date that differs for you.
        </p>
      </Disclosure>
      {canWrite && starters.length ? (
        <Card className="mb-4 flex flex-col gap-2">
          <h2 className="font-medium">Start with a list</h2>
          {/* One list per line: in a wrapping row a button that narrowed to "Saving…" moved the next
              one under the pointer, so a double press added both lists (bug t2-2). */}
          <div className="flex min-w-0 flex-col items-start gap-3">
            {starters.map((s) =>
              s.to_add === 0 ? (
                <p key={s.key} className="flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-muted">
                  <Badge tone="success">Added</Badge> {s.label} ({s.events})
                  {s.removed ? <span>{s.removed === 1 ? "1 date removed: restore it below." : `${s.removed} dates removed: restore them below.`}</span> : null}
                </p>
              ) : (
                <ActionForm
                  key={s.key}
                  action={addStarter.bind(null, org, brand, s.key)}
                  submitLabel={s.to_add === s.events ? `Add ${s.label} (${s.events})` : `Add the ${s.to_add} missing ${s.label}`}
                  variant="secondary"
                  pendingLabel="Adding the dates…"
                  wrapLabel
                />
              ),
            )}
          </div>
        </Card>
      ) : null}
      <h2 className="mb-2 font-medium">Coming up in the next 120 days</h2>
      {upcoming.length === 0 ? (
        <Card className="mb-4">
          <EmptyState title="Nothing coming up">Add a starter list or your own dates below.</EmptyState>
        </Card>
      ) : (
        <ul className="mb-6 flex flex-col gap-3" data-testid="upcoming-events">
          {upcoming.map(({ event, plan }) => {
            const where = behindLabel(plan.behind, plan.planned_entries);
            const slot = firstPostSlot(plan.publish_by, timeZone);
            return (
              <li key={event.id}>
                <Card className="flex flex-col gap-2">
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="font-medium">{event.name}</span>
                    <span className="text-[0.8125rem] text-fg-muted">
                      {kindLabel(event.kind)}, {datesText(event.starts_on, event.ends_on)}
                    </span>
                    <Badge tone={where.tone}>{where.label}</Badge>
                  </div>
                  <p className="text-[0.8125rem]">
                    Start planning {dayText(plan.plan_from)}, brief by {dayText(plan.brief_by)}, first post by {dayText(plan.publish_by)}.
                  </p>
                  {canWrite ? (
                    <Disclosure label="Add a post for it to the calendar" openLabel="Hide the post form">
                      <ActionForm action={planEntry.bind(null, org, brand)} submitLabel="Add to calendar" resetOnSuccess className="flex flex-col gap-4 pt-2">
                        <EntryFields idPrefix={`fest-${event.id}`} choices={choices} start={{ topic: event.name, ...slot }} />
                        <input type="hidden" name="status" value="idea" />
                        <input
                          type="hidden"
                          name="note"
                          value={`From Festivals & seasons: ${event.name}, ${datesText(event.starts_on, event.ends_on)}.`}
                        />
                      </ActionForm>
                    </Disclosure>
                  ) : null}
                </Card>
              </li>
            );
          })}
        </ul>
      )}
      <h2 className="mb-2 font-medium">All dates</h2>
      {events.length === 0 ? (
        <Card className="mb-4">
          <EmptyState title="No dates yet">Add a starter list or your own dates.</EmptyState>
        </Card>
      ) : (
        <Card className="mb-4">
          <ul className="flex flex-col divide-y divide-border" data-testid="season-events">
            {events.map((e) => (
              <li key={e.id} className="flex flex-col gap-1 py-2">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="font-medium">{e.name}</span>
                  <span className="text-[0.8125rem] text-fg-muted">
                    {kindLabel(e.kind)}, {datesText(e.starts_on, e.ends_on)}, plan {e.lead_days} days ahead
                    {e.regions.length ? `, in ${e.regions.join(", ")}` : ""}
                  </span>
                  {e.source === "starter" ? <Badge tone="neutral">Starter date</Badge> : null}
                </div>
                {e.note ? <p className="text-[0.8125rem] text-fg-muted">{e.note}</p> : null}
                {canWrite ? (
                  <Disclosure label="Change or remove" openLabel="Hide">
                    <div className="flex flex-col gap-3 pt-2">
                      <ActionForm action={changeEvent.bind(null, org, brand, e.id)} submitLabel="Save" className="flex flex-col gap-3">
                        <EventFields id={`ev-${e.id}`} e={e} />
                      </ActionForm>
                      <div>
                        <ConfirmAction
                          action={removeEvent.bind(null, org, brand, e.id)}
                          label="Remove this date"
                          question={`Remove ${e.name}? It leaves the list and Coming up. You can restore it from Removed dates.`}
                          confirmLabel="Yes, remove it"
                          pendingLabel="Removing…"
                        />
                      </div>
                    </div>
                  </Disclosure>
                ) : null}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {removed.length ? (
        <Disclosure label={`Removed dates (${removed.length})`} openLabel="Hide removed dates" className="mb-4">
          <Card className="mt-2">
            <ul className="flex flex-col divide-y divide-border" data-testid="removed-season-events">
              {removed.map((e) => (
                <li key={e.id} className="flex flex-wrap items-center gap-3 py-2">
                  <span className="font-medium">{e.name}</span>
                  <span className="text-[0.8125rem] text-fg-muted">
                    {kindLabel(e.kind)}, {datesText(e.starts_on, e.ends_on)}
                  </span>
                  {e.source === "starter" ? <Badge tone="neutral">Starter date</Badge> : null}
                  {canWrite ? (
                    <ActionForm
                      action={restoreEvent.bind(null, org, brand, e.id)}
                      submitLabel="Restore"
                      submitAriaLabel={`Restore ${e.name}`}
                      pendingLabel="Restoring…"
                      variant="secondary"
                      size="sm"
                      resumeKey={e.id}
                    />
                  ) : null}
                </li>
              ))}
            </ul>
          </Card>
        </Disclosure>
      ) : null}
      {canWrite ? (
        <Card className="flex flex-col gap-3">
          <h2 className="font-medium">Add a date</h2>
          <ActionForm action={addEvent.bind(null, org, brand)} submitLabel="Add" resetOnSuccess className="flex flex-col gap-3">
            <EventFields id="ev-new" />
          </ActionForm>
        </Card>
      ) : null}
    </>
  );
}

function EventFields({ id, e }: { id: string; e?: SeasonEvent }) {
  return (
    <>
      <Field id={`${id}-name`} label="Name">
        <Input id={`${id}-name`} name="name" maxLength={120} required defaultValue={e?.name} />
      </Field>
      <Field id={`${id}-kind`} label="Kind">
        <Select id={`${id}-kind`} name="kind" defaultValue={e?.kind ?? "festival"}>
          {EVENT_KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </Select>
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field id={`${id}-starts`} label="First day">
          <Input id={`${id}-starts`} name="starts_on" type="date" required defaultValue={e?.starts_on} />
        </Field>
        <Field id={`${id}-ends`} label="Last day (optional)">
          <Input id={`${id}-ends`} name="ends_on" type="date" defaultValue={e && e.ends_on !== e.starts_on ? e.ends_on : undefined} />
        </Field>
      </div>
      {/* Kept in the page when closed: an edit sends every field, so closed fields must not
          fall back to their defaults and wipe the saved regions and note. */}
      <Disclosure keepMounted label="More options" openLabel="Fewer options">
        <div className="flex flex-col gap-3 pt-2">
          <Field id={`${id}-lead`} label="Days ahead to plan">
            <Input id={`${id}-lead`} name="lead_days" type="number" min={0} max={180} defaultValue={e?.lead_days ?? 30} />
          </Field>
          <Field id={`${id}-regions`} label="Where (optional)" hint="Country or state codes separated by commas, for example IN, IN-KL.">
            <Input id={`${id}-regions`} name="regions" defaultValue={e?.regions.join(", ")} />
          </Field>
          <Field id={`${id}-note`} label="Note (optional)">
            <Input id={`${id}-note`} name="note" maxLength={500} defaultValue={e?.note ?? ""} />
          </Field>
        </div>
      </Disclosure>
    </>
  );
}
