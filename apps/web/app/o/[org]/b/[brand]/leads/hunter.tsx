import { Badge, Card, Disclosure, EmptyState, Field, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { BUDGETS, PERSON_STAGES, STAGES, TIMINGS, channelLabel, reasonText, stageInfo, type Stage } from "@/lib/lead-hunter";
import { count } from "@/lib/numbers";

import { checkLead, findLeads } from "./hunter-actions";

export type HuntedList = components["schemas"]["HuntedLeadsOut"];
type HuntedLead = HuntedList["leads"][number];

const href = (base: string, stage: Stage | undefined, realm: string) => {
  const q = new URLSearchParams();
  if (stage) q.set("stage", stage);
  if (realm === "demo") q.set("data", "demo");
  const s = q.toString();
  return `${base}/leads${s ? `?${s}` : ""}`;
};

/**
 * Lead Hunter part 1: the people who showed a buying sign, by stage (rule lead-stage@1),
 * each with why it is in that stage and a check a person fills in. Leads come only from
 * people who already talk to the brand; finding them reads and sends nothing.
 */
export function HunterLeads({
  org,
  brand,
  base,
  list,
  stage,
  realm,
  canManage,
  when,
}: {
  org: string;
  brand: string;
  base: string;
  list: HuntedList;
  stage: Stage | undefined;
  realm: "live" | "demo";
  canManage: boolean;
  when: (iso: string) => string;
}) {
  const counts = list.counts[realm] ?? {};
  const total = STAGES.reduce((n, s) => n + (counts[s] ?? 0), 0);
  const demoTotal = STAGES.reduce((n, s) => n + (list.counts.demo?.[s] ?? 0), 0);
  const last = list.last_hunt;
  return (
    <section aria-labelledby="hunter" className="flex flex-col gap-4">
      <h2 id="hunter" className="sr-only">
        Leads by stage
      </h2>
      <div className="flex flex-wrap items-center gap-3">
        {canManage ? (
          <ActionForm action={findLeads.bind(null, org, brand)} submitLabel="Find new leads" pendingLabel="Looking…" />
        ) : null}
        <p className="text-[0.8125rem] text-fg-muted" data-testid="last-hunt">
          {last
            ? `Last looked ${when(last.created_at)}: read ${count(last.read)}, found ${count(last.found)} new.`
            : "Not looked yet. Lead Hunter reads your comments, WhatsApp messages and sign-ups for buying signs, such as asking the price or how to book."}
        </p>
      </div>

      <div role="region" aria-label="Leads by stage" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {STAGES.map((s) => {
          const info = stageInfo(s);
          return (
            <Link
              key={s}
              href={href(base, stage === s ? undefined : s, realm)}
              className="mos-glass-stat"
              aria-current={stage === s ? "page" : undefined}
              title={info.hint}
              data-testid={`stage-${s}`}
            >
              <span className="glass-stat-label block">{info.label}</span>
              <span className="glass-stat-value block">{count(counts[s] ?? 0)}</span>
            </Link>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="font-medium">
          {stage ? `${stageInfo(stage).label}: ${count(counts[stage] ?? 0)}` : `All leads: ${count(total)}`}
          {realm === "demo" ? " (sample)" : ""}
        </span>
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
      </div>

      {list.leads.length === 0 ? (
        <Card>
          <EmptyState title={stage ? `No leads ${stageInfo(stage).label.toLowerCase()}` : "No leads found yet"}>
            Leads appear when someone asks the price, how to book or order, or signs up. Lead Hunter only looks at people who already
            talk to you.
          </EmptyState>
        </Card>
      ) : (
        <ul className="flex flex-col gap-3" data-testid="hunted-leads">
          {list.leads.map((lead) => (
            <LeadCard key={lead.id} lead={lead} org={org} brand={brand} base={base} canManage={canManage} when={when} />
          ))}
        </ul>
      )}
    </section>
  );
}

function LeadCard({
  lead,
  org,
  brand,
  base,
  canManage,
  when,
}: {
  lead: HuntedLead;
  org: string;
  brand: string;
  base: string;
  canManage: boolean;
  when: (iso: string) => string;
}) {
  const info = stageInfo(lead.stage);
  const signs = `${count(lead.signals)} ${lead.signals === 1 ? "sign" : "signs"}`;
  return (
    <li>
      <Card className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-3">
          {lead.contact_id ? (
            <Link className="font-medium text-accent hover:underline" href={`${base}/contacts/${lead.contact_id}`}>
              {lead.display_name}
            </Link>
          ) : (
            <span className="font-medium">{lead.display_name}</span>
          )}
          <Badge tone={info.tone}>{info.label}</Badge>
          <Badge tone="neutral">{channelLabel(lead.channel)}</Badge>
          {lead.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          <span className="ml-auto text-[0.8125rem] text-fg-muted">
            {signs}, last {when(lead.last_signal_at)}
          </span>
        </div>
        <p className="text-[0.8125rem]" data-testid="lead-reason">
          {lead.stage_by === "person" ? `Set by your team: ${lead.stage_reason}` : reasonText(lead.stage_reason)}
        </p>
        {lead.need || lead.note ? (
          <p className="text-[0.8125rem] text-fg-muted">
            {lead.need ? `Needs: ${lead.need}. ` : ""}
            {lead.note ?? ""}
          </p>
        ) : null}
        {canManage ? (
          <Disclosure keepMounted label="Check this lead" openLabel="Close the check">
            <ActionForm
              action={checkLead.bind(null, org, brand, lead.id)}
              submitLabel="Save the check"
              resumeKey={`lead-${lead.id}`}
              className="flex flex-col gap-3 pt-2"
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
              <Field id={`note-${lead.id}`} label="Note for your team">
                <Textarea id={`note-${lead.id}`} name="note" rows={2} maxLength={1000} defaultValue={lead.note ?? ""} />
              </Field>
            </ActionForm>
          </Disclosure>
        ) : null}
      </Card>
    </li>
  );
}
