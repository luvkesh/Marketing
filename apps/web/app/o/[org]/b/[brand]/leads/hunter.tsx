import { Badge, Field, Input, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { ChannelLogo } from "@/components/channel-logo";
import { CopyField } from "@/components/copy-field";
import { clockLabel } from "@/lib/booking";
import { BUDGETS, PERSON_STAGES, STAGES, TIMINGS, channelLabel, reasonText, stageInfo, type Stage } from "@/lib/lead-hunter";
import { count } from "@/lib/numbers";
import { localInput } from "@/lib/publishing";

import { checkLead, findLeads } from "./hunter-actions";

/** "Tue 29, 11:00 am": short enough for a tag on a card. */
const callShort = (iso: string, zone: string) =>
  `${new Intl.DateTimeFormat("en-IN", { timeZone: zone, weekday: "short", day: "numeric" }).format(new Date(iso))}, ${clockLabel(iso, zone)}`;
/** "28 Dec": the day of a sign on a card. */
const dayShort = (iso: string, zone: string) =>
  new Intl.DateTimeFormat("en-IN", {
    timeZone: zone,
    day: "numeric",
    month: "short",
  }).format(new Date(iso));

export type HuntedList = components["schemas"]["HuntedLeadsOut"];
type HuntedLead = HuntedList["leads"][number];

const href = (base: string, stage: Stage | undefined, realm: string, due = false) => {
  const q = new URLSearchParams();
  if (stage) q.set("stage", stage);
  if (due) q.set("due", "1");
  if (realm === "demo") q.set("data", "demo");
  const s = q.toString();
  return `${base}/leads${s ? `?${s}` : ""}`;
};

/** The lanes of the board, in the order a lead moves; won and lost are counts in the head. */
const LANES: readonly Stage[] = ["watching", "checking", "ready", "booked"];

function hueOf(id: string): number {
  let h = 0;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) % 997;
  return h % 6;
}

/**
 * Lead Hunter part 1: the people who showed a buying sign, on a board by stage (rule
 * lead-stage@1), each with why it is in that stage. Picking a lead opens its check beside
 * the board. Leads come only from people who already talk to the brand; finding them reads
 * and sends nothing.
 */
export function HunterLeads({
  org,
  brand,
  base,
  list,
  stage,
  realm,
  due,
  canManage,
  when,
  zone,
  picked,
}: {
  org: string;
  brand: string;
  base: string;
  list: HuntedList;
  stage: Stage | undefined;
  realm: "live" | "demo";
  due: boolean;
  canManage: boolean;
  when: (iso: string) => string;
  zone: string;
  /** The lead whose check is open (?lead=). */
  picked?: string | undefined;
}) {
  const dueCount = list.due?.[realm] ?? 0;
  const counts = list.counts[realm] ?? {};
  const total = STAGES.reduce((n, s) => n + (counts[s] ?? 0), 0);
  const demoTotal = STAGES.reduce((n, s) => n + (list.counts.demo?.[s] ?? 0), 0);
  const last = list.last_hunt;
  const lanes: readonly Stage[] = stage ? [stage] : LANES;
  const chosen = list.leads.find((l) => l.id === picked) ?? null;
  const pick = (id: string) => {
    const q = new URLSearchParams();
    if (stage) q.set("stage", stage);
    if (due) q.set("due", "1");
    if (realm === "demo") q.set("data", "demo");
    q.set("lead", id);
    return `${base}/leads?${q.toString()}#check`;
  };
  const stageLink = (s: Stage, extra?: string) => (
    <Link
      key={s}
      href={href(base, stage === s ? undefined : s, realm, due)}
      className={`mos-board-head${extra ? ` ${extra}` : ""}`}
      data-stage={s}
      aria-current={stage === s ? "page" : undefined}
      title={stageInfo(s).hint}
      data-testid={`stage-${s}`}
    >
      <span>{stageInfo(s).label}</span>
      <b>{count(counts[s] ?? 0)}</b>
    </Link>
  );
  return (
    <section aria-labelledby="hunter" className="flex flex-col gap-4">
      <h2 id="hunter" className="sr-only">
        Leads by stage
      </h2>
      <div className="flex flex-wrap items-center gap-3">
        {canManage ? (
          <ActionForm action={findLeads.bind(null, org, brand)} submitLabel="Find new leads" pendingLabel="Looking…" />
        ) : null}
        <p className="min-w-0 flex-1 basis-64 text-[0.8125rem] text-fg-muted" data-testid="last-hunt">
          {last
            ? `Last looked ${when(last.created_at)}: read ${count(last.read)}, found ${count(last.found)} new.`
            : "Not looked yet. Lead Hunter reads your comments, WhatsApp messages and sign-ups for buying signs, such as asking the price or how to book."}
        </p>
        {realm === "demo" ? (
          <span className="mos-live" data-tone="warning">
            Sample leads
          </span>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <span className="font-medium">
          {due ? `Follow-ups due: ${count(list.leads.length)} · ` : ""}
          {stage ? `${stageInfo(stage).label}: ${count(counts[stage] ?? 0)}` : `All leads: ${count(total)}`}
          {realm === "demo" ? " (sample)" : ""}
        </span>
        {due ? (
          <Link className="text-accent hover:underline" href={href(base, stage, realm)}>
            Show every lead
          </Link>
        ) : (
          <Link className="text-accent hover:underline" href={href(base, undefined, realm, true)} data-testid="due-link">
            {dueCount ? `${count(dueCount)} ${dueCount === 1 ? "follow-up" : "follow-ups"} due now` : "No follow-ups due"}
          </Link>
        )}
        {stage ? (
          <Link className="text-accent hover:underline" href={href(base, undefined, realm)}>
            Show every stage
          </Link>
        ) : null}
        {realm === "demo" ? (
          <Link className="text-accent hover:underline" href={href(base, stage, "live")}>
            Show your real leads
          </Link>
        ) : demoTotal ? (
          <Link className="flex items-center gap-2 text-accent hover:underline" href={href(base, stage, "demo")}>
            Show {count(demoTotal)} sample leads <Badge tone="warning">Demo data</Badge>
          </Link>
        ) : null}
        <span className="ml-auto flex gap-2">
          {(["won", "lost"] as const).filter((s) => s !== stage).map((s) => stageLink(s, "mos-board-head-small"))}
        </span>
      </div>

      <div role="region" aria-label="Leads by stage" className="mos-board" data-testid="hunted-leads">
        {lanes.map((s) => {
          const here = list.leads.filter((l) => l.stage === s);
          return (
            <div key={s} className="mos-board-col" data-stage={s}>
              {stageLink(s)}
              {here.length ? (
                <ul className="flex flex-col gap-2" aria-label={stageInfo(s).label}>
                  {here.map((lead) => (
                    <LeadCard
                      key={lead.id}
                      lead={lead}
                      base={base}
                      zone={zone}
                      open={canManage ? pick(lead.id) : null}
                      chosen={lead.id === chosen?.id}
                    />
                  ))}
                </ul>
              ) : (
                <p className="mos-board-empty">
                  {list.leads.length === 0 && s === lanes[0] ? (
                    <>
                      <strong className="block font-semibold text-fg">
                        {due
                          ? "No follow-ups due"
                          : stage
                            ? `No leads ${stageInfo(stage).label.toLowerCase()}`
                            : "No leads found yet"}
                      </strong>
                      Leads appear when someone asks the price, how to book or order, or signs up.
                    </>
                  ) : s === "booked" ? (
                    "Booked calls show here."
                  ) : (
                    "No one here yet."
                  )}
                </p>
              )}
            </div>
          );
        })}
      </div>

      {chosen && canManage ? <CheckPanel lead={chosen} org={org} brand={brand} zone={zone} /> : null}
    </section>
  );
}

function LeadCard({
  lead,
  base,
  zone,
  open,
  chosen,
}: {
  lead: HuntedLead;
  base: string;
  zone: string;
  open: string | null;
  chosen: boolean;
}) {
  const signs = `${count(lead.signals)} ${lead.signals === 1 ? "sign" : "signs"}`;
  return (
    <li className="mos-lead" data-chosen={chosen ? "" : undefined} data-stage={lead.stage}>
      <span className="mos-avatar" data-hue={hueOf(lead.id)} aria-hidden="true">
        {(lead.display_name.trim()[0] ?? "?").toUpperCase()}
        <ChannelLogo channel={lead.channel.replace(/_dm$/, "")} tile size={18} className="mos-avatar-badge" />
      </span>
      <span className="min-w-0">
        {lead.contact_id ? (
          <Link className="mos-lead-name hover:underline" href={`${base}/contacts/${lead.contact_id}`}>
            {lead.display_name}
          </Link>
        ) : (
          <span className="mos-lead-name">{lead.display_name}</span>
        )}
        <span className="mos-lead-meta">
          {channelLabel(lead.channel)} · {signs}, last {dayShort(lead.last_signal_at, zone)}
        </span>
      </span>
      {lead.last_excerpt ? <q className="mos-lead-quote">{lead.last_excerpt}</q> : null}
      <p className="mos-lead-why text-fg-muted" data-testid="lead-reason">
        {lead.stage_by === "person" ? `Set by your team: ${lead.stage_reason}` : reasonText(lead.stage_reason)}
      </p>
      {lead.need ? <p className="mos-lead-why text-fg-muted">Needs: {lead.need}.</p> : null}
      <div className="mos-lead-foot">
        {lead.next_call_at ? (
          <span className="mos-tag" data-tone="good" data-testid="lead-call">
            Call {callShort(lead.next_call_at, zone)}
          </span>
        ) : lead.follow_up_at ? (
          <span
            className="mos-tag"
            data-tone={new Date(lead.follow_up_at) <= new Date() ? "warning" : undefined}
            data-testid="lead-follow-up"
            title={lead.follow_up_note ?? undefined}
          >
            Follow up {dayShort(lead.follow_up_at, zone)}
          </span>
        ) : null}
        {open ? (
          <Link
            className="ml-auto font-medium text-accent hover:text-accent-strong"
            href={open}
            aria-current={chosen ? "true" : undefined}
          >
            Check this lead ›
          </Link>
        ) : null}
      </div>
    </li>
  );
}

/** The check of the picked lead: one panel under the board, not a form inside every card. */
function CheckPanel({ lead, org, brand, zone }: { lead: HuntedLead; org: string; brand: string; zone: string }) {
  return (
    <section id="check" className="mos-panel scroll-mt-20" aria-label={`Check ${lead.display_name}`}>
      <div className="mos-panel-head">
        <h3 className="mos-panel-title">Check {lead.display_name}</h3>
        <span className="mos-tag" data-stage={lead.stage}>
          {stageInfo(lead.stage).label}
        </span>
      </div>
      {lead.note ? <p className="text-[0.8125rem] text-fg-muted">{lead.note}</p> : null}
      {lead.follow_up_note ? <p className="text-[0.8125rem]">Next: {lead.follow_up_note}</p> : null}
      {lead.booking_url ? (
        <div data-testid="booking-link">
          <CopyField
            label="Booking link"
            value={lead.booking_url}
            hint="Send it in your reply. They pick a free time and leave a number; the call shows here."
          />
        </div>
      ) : null}
      <ActionForm
        key={lead.id}
        action={checkLead.bind(null, org, brand, lead.id, zone)}
        submitLabel="Save the check"
        resumeKey={`lead-${lead.id}`}
        className="flex flex-col gap-3"
      >
        <Field id={`need-${lead.id}`} label="What do they need?" hint="In their words, such as a weekend trip for two.">
          <Textarea id={`need-${lead.id}`} name="need" rows={2} maxLength={500} defaultValue={lead.need ?? ""} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field id={`timing-${lead.id}`} label="When do they want it?">
            <Select id={`timing-${lead.id}`} name="timing" defaultValue={lead.timing}>
              {TIMINGS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field id={`budget-${lead.id}`} label="Does the budget fit?">
            <Select id={`budget-${lead.id}`} name="budget" defaultValue={lead.budget}>
              {BUDGETS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field id={`stage-${lead.id}`} label="Stage">
            <Select id={`stage-${lead.id}`} name="stage" defaultValue={lead.stage_by === "person" ? lead.stage : "auto"}>
              {PERSON_STAGES.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            id={`follow-${lead.id}`}
            label="Follow up on"
            hint={`Your business's time zone (${zone}). Leave empty for none.`}
          >
            <Input
              id={`follow-${lead.id}`}
              name="follow_up_local"
              type="datetime-local"
              defaultValue={lead.follow_up_at ? localInput(lead.follow_up_at, zone) : ""}
            />
          </Field>
          <Field id={`follow-note-${lead.id}`} label="What to do then">
            <Input
              id={`follow-note-${lead.id}`}
              name="follow_up_note"
              maxLength={300}
              defaultValue={lead.follow_up_note ?? ""}
              placeholder="Send the prices for two"
            />
          </Field>
        </div>
        <Field id={`note-${lead.id}`} label="Note for your team">
          <Textarea id={`note-${lead.id}`} name="note" rows={2} maxLength={1000} defaultValue={lead.note ?? ""} />
        </Field>
      </ActionForm>
    </section>
  );
}
