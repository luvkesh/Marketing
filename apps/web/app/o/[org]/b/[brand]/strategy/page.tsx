import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Textarea } from "@mos/ui";
import { Compass } from "lucide-react";

import { ActionForm } from "@/components/action-form";
import { SelfApproveTick } from "@/components/self-approve-form";
import { SELF_APPROVE_NOTE_WROTE, SELF_APPROVED_LABEL } from "@/lib/approvals";
import { can, rightsIn } from "@/lib/roles";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { todayIn } from "@/lib/calendar";
import { dateRange, dayLabel } from "@/lib/periods";
import {
  byPeriod,
  diff,
  overlaps,
  pillarLabel,
  type Strategy,
  STRATEGY_STATUS,
  type StrategyDiff,
  unchanged,
} from "@/lib/strategy";

import { createStrategy, editStrategy, moveStrategy, nextVersion } from "./actions";
import { type GoalChoice, StrategyGoalChoices } from "./goal-choices";
import { PillarRows } from "./pillar-rows";

function RealmBadge({ realm }: { realm: string }) {
  if (realm === "live") return null;
  return <Badge tone="warning">{realm === "demo" ? "Demo data" : "Test data"}</Badge>;
}

/** The day of a timestamp in the business's time zone, not UTC's (r1-N2). */
const day = (timestamp: string | null | undefined, timeZone: string) =>
  timestamp ? dayLabel(todayIn(timeZone, new Date(timestamp))) : null;

export default async function StrategyPage({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(`${base}/strategy`);
  const [strategies, current, objectives, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/strategies", { params: { path, query: { limit: 200 } } })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/strategies/current", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  // Writers draft and send; approvers decide. Each sees only the controls they can use.
  const rights = rightsIn(me, org);
  const may = { write: can(rights, "planning.write"), approve: can(rights, "strategy.approve") };
  const byId = new Map(strategies.map((s) => [s.id, s]));
  const objectiveName = new Map(objectives.map((o) => [o.id, o.name]));
  const activeObjectives: GoalChoice[] = objectives
    .filter((o) => o.status === "active")
    .map((o) => ({ id: o.id, name: o.name, start: o.timeframe_start, end: o.timeframe_end }));
  const groups = byPeriod(strategies);
  const timeZone = await brandTimeZone(org, brand);
  const today = todayIn(timeZone);

  return (
    <>
      <PageHeader
        title="Strategy"
        description="Your marketing plan for a period: what you'll do, why, and the goals it serves. Someone other than its writer approves each version (in a one-person team the writer may, marked self-approved), and an approved version never changes."
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="in-force">
            <h2 id="in-force" className="mb-2 font-medium">
              In use today
            </h2>
            {current.length === 0 ? (
              <p className="text-sm text-fg-muted">No approved strategy covers today.</p>
            ) : (
              <ul className="flex flex-col gap-1 text-sm">
                {current.map((s) => (
                  <li key={s.id}>
                    <a href={`#strategy-${s.id}`} className="text-accent hover:underline">
                      {s.title}
                    </a>
                    <span className="text-fg-muted">
                      {" "}
                      · version {s.version} · {dateRange(s.period_start, s.period_end)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          {strategies.length === 0 ? (
            <Card>
              <EmptyState title="No strategy yet" icon={Compass}>
                Write a draft for a period with the form. Someone who can approve, and who did not write it, approves it.
              </EmptyState>
            </Card>
          ) : null}
          {groups.map((group) => {
            const label = dateRange(group.start, group.end);
            // Another strategy's period sharing days with this one (a quarter inside a year,
            // or a mistake): say so, and which one is used where both are approved.
            const overlapping = groups.filter(
              (g) => g !== group && overlaps(g, group) && g.versions.some((v) => v.status !== "superseded"),
            );
            return (
              <section key={`${group.start}/${group.end}`} aria-label={`Period ${label}`} className="flex flex-col gap-3">
                <h2 className="font-medium">{label}</h2>
                {overlapping.length > 0 ? (
                  <p className="text-[0.8125rem] text-fg-muted">
                    Overlaps {overlapping.map((g) => dateRange(g.start, g.end)).join(" and ")}. On a day both approved
                    strategies cover, the one with the shorter period is used. To change this period&apos;s strategy, start its
                    next version instead of a new strategy.
                  </p>
                ) : null}
                {group.versions
                  .filter((s) => s.status !== "superseded")
                  .map((s) => (
                    <StrategyCard
                      key={s.id}
                      s={s}
                      basis={s.based_on_id ? byId.get(s.based_on_id) : undefined}
                      org={org}
                      brand={brand}
                      objectiveName={objectiveName}
                      activeObjectives={activeObjectives}
                      may={may}
                      me={me.id}
                      timeZone={timeZone}
                    />
                  ))}
                {group.versions.some((s) => s.status === "superseded") ? (
                  <Disclosure
                    label={`Earlier versions (${group.versions.filter((s) => s.status === "superseded").length})`}
                    openLabel="Hide earlier versions"
                  >
                    <div className="flex flex-col gap-3">
                      {group.versions
                        .filter((s) => s.status === "superseded")
                        .map((s) => (
                          <StrategyCard
                            key={s.id}
                            s={s}
                            basis={s.based_on_id ? byId.get(s.based_on_id) : undefined}
                            org={org}
                            brand={brand}
                            objectiveName={objectiveName}
                            activeObjectives={activeObjectives}
                            may={may}
                            me={me.id}
                            timeZone={timeZone}
                          />
                        ))}
                    </div>
                  </Disclosure>
                ) : null}
              </section>
            );
          })}
        </div>

        {may.write ? (
        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="new-strategy">
            <h2 id="new-strategy" className="mb-1 font-medium">
              New strategy
            </h2>
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              Saved as a draft. To change an approved strategy, start its next version on it instead.
            </p>
            <ActionForm action={createStrategy.bind(null, org, brand)} submitLabel="Save draft" resetOnSuccess>
              <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2">
                <Field id="period_start" label="From">
                  <Input id="period_start" name="period_start" type="date" required />
                </Field>
                <Field id="period_end" label="To (included)">
                  <Input id="period_end" name="period_end" type="date" required />
                </Field>
              </div>
              <Field id="title" label="Title">
                <Input id="title" name="title" required maxLength={200} />
              </Field>
              <Field id="summary" label="Summary" hint="What you will do this period, and why.">
                <Textarea id="summary" name="summary" required maxLength={20000} rows={6} />
              </Field>
              <PillarRows id="new" />
              <StrategyGoalChoices goals={activeObjectives} idPrefix="new" today={today} />
            </ActionForm>
          </Card>
        </div>
        ) : null}
      </div>
    </>
  );
}

function StrategyCard({
  s,
  basis,
  org,
  brand,
  objectiveName,
  activeObjectives,
  may,
  me,
  timeZone,
}: {
  s: Strategy;
  basis: Strategy | undefined;
  org: string;
  brand: string;
  objectiveName: Map<string, string>;
  activeObjectives: GoalChoice[];
  may: { write: boolean; approve: boolean };
  me: string;
  timeZone: string;
}) {
  const status = STRATEGY_STATUS[s.status];
  const changes = basis ? diff(basis, s) : null;
  // A draft may still link an objective that has since been archived: keep it choosable.
  const choosable: GoalChoice[] = [
    ...activeObjectives,
    ...s.objective_ids
      .filter((id) => !activeObjectives.some((o) => o.id === id))
      .map((id) => ({ id, name: objectiveName.get(id) ?? "Unknown goal", start: s.period_start, end: s.period_end })),
  ];
  const events = [
    `Drafted ${day(s.created_at, timeZone)}`,
    s.submitted_at ? `sent for review ${day(s.submitted_at, timeZone)}` : null,
    // Sent back: the review date stays on record, but it is a draft again now.
    s.status === "draft" && s.submitted_at ? "sent back to draft" : null,
    s.approved_at ? `approved ${day(s.approved_at, timeZone)}` : null,
    s.superseded_at ? `replaced ${day(s.superseded_at, timeZone)}` : null,
  ].filter(Boolean);
  return (
    <Card id={`strategy-${s.id}`} role="article" aria-label={`Version ${s.version}`} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h3 className="font-medium wrap-anywhere">
            <span className="text-fg-muted">Version {s.version} · </span>
            {s.title}
          </h3>
          <p className="text-[0.75rem] text-fg-muted">
            {events.join(", ")}
            {basis ? ` · started from version ${basis.version}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Badge tone={status.tone}>{status.label}</Badge>
          {s.self_approved ? <Badge tone="info">{SELF_APPROVED_LABEL}</Badge> : null}
          <RealmBadge realm={s.data_realm} />
        </div>
      </div>
      {s.review_note ? <p className="text-[0.8125rem]">Review note: {s.review_note}</p> : null}
      <p className="max-w-prose whitespace-pre-line text-sm wrap-anywhere">{s.summary}</p>
      {s.pillars.length > 0 ? (
        <table className="w-full text-[0.8125rem]">
          <caption className="mb-1 text-left text-[0.8125rem] font-medium">
            <GlossaryTerm id="content_pillar">Main themes</GlossaryTerm>
          </caption>
          <thead className="text-left text-fg-muted">
            <tr>
              <th className="py-1 pr-2 font-medium">Theme</th>
              <th className="py-1 pr-2 text-right font-medium">
                <GlossaryTerm id="content_mix" />
              </th>
              <th className="py-1 font-medium">Description</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {s.pillars.map((p) => (
              <tr key={p.key}>
                <th scope="row" className="py-1 pr-2 text-left font-normal">
                  {p.name}
                </th>
                <td className="py-1 pr-2 text-right tabular-nums">
                  {p.mix_target_pct === null ? "-" : `${p.mix_target_pct}%`}
                </td>
                <td className="py-1 text-fg-muted">{p.description ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="text-[0.8125rem] text-fg-muted">No main themes.</p>
      )}
      <p className="text-[0.8125rem]">
        <span className="text-fg-muted">Goals: </span>
        {s.objective_ids.map((id) => objectiveName.get(id) ?? "Unknown").join(", ") || "None"}
      </p>
      {basis && changes ? (
        <Disclosure label={`Changes from version ${basis.version}`} openLabel={`Hide changes from version ${basis.version}`}>
          <Changes d={changes} objectiveName={objectiveName} />
        </Disclosure>
      ) : null}
      <Actions s={s} org={org} brand={brand} choosable={choosable} may={may} mine={s.created_by_id === me} />
    </Card>
  );
}

function Changes({ d, objectiveName }: { d: StrategyDiff; objectiveName: Map<string, string> }) {
  if (unchanged(d)) return <p className="text-[0.8125rem] text-fg-muted">No changes yet.</p>;
  const name = (id: string) => objectiveName.get(id) ?? "Unknown goal";
  return (
    <div className="flex flex-col gap-3 text-[0.8125rem]">
      {d.title ? (
        <p>
          Title: <del className="text-danger">{d.title.before}</del> → <ins className="text-success no-underline">{d.title.after}</ins>
        </p>
      ) : null}
      {d.summary ? (
        <div>
          <p className="mb-1 font-medium">Summary</p>
          <div className="flex flex-col font-mono text-[0.75rem]">
            {d.summary.map((line, i) =>
              line.kind === "added" ? (
                <ins key={i} className="whitespace-pre-wrap text-success no-underline">
                  + {line.text}
                </ins>
              ) : line.kind === "removed" ? (
                <del key={i} className="whitespace-pre-wrap text-danger">
                  − {line.text}
                </del>
              ) : (
                <span key={i} className="whitespace-pre-wrap text-fg-muted">
                  {"  "}
                  {line.text}
                </span>
              ),
            )}
          </div>
        </div>
      ) : null}
      {d.pillars.added.length + d.pillars.removed.length + d.pillars.changed.length > 0 ? (
        <div>
          <p className="mb-1 font-medium">Main themes</p>
          <ul className="flex flex-col gap-0.5">
            {d.pillars.added.map((p) => (
              <li key={`a-${p.key}`}>
                <ins className="text-success no-underline">Added {pillarLabel(p)}</ins>
              </li>
            ))}
            {d.pillars.removed.map((p) => (
              <li key={`r-${p.key}`}>
                <del className="text-danger">Removed {pillarLabel(p)}</del>
              </li>
            ))}
            {d.pillars.changed.map(({ before, after }) => (
              <li key={`c-${after.key}`}>
                Changed {pillarLabel(before)} → {pillarLabel(after)}
                {before.description !== after.description ? " (description changed)" : ""}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {d.objectives.added.length + d.objectives.removed.length > 0 ? (
        <div>
          <p className="mb-1 font-medium">Goals</p>
          <ul className="flex flex-col gap-0.5">
            {d.objectives.added.map((id) => (
              <li key={`a-${id}`}>
                <ins className="text-success no-underline">Added {name(id)}</ins>
              </li>
            ))}
            {d.objectives.removed.map((id) => (
              <li key={`r-${id}`}>
                <del className="text-danger">Removed {name(id)}</del>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function Actions({
  s,
  org,
  brand,
  choosable,
  may,
  mine,
}: {
  s: Strategy;
  org: string;
  brand: string;
  choosable: GoalChoice[];
  may: { write: boolean; approve: boolean };
  /** The caller wrote this version. */
  mine: boolean;
}) {
  // Each form is keyed on the version's state: React would otherwise keep a form's last message
  // ("Sent for review.") across a round trip, as the forms sit in the same place on the card.
  const at = `${s.id}-${s.status}-${s.version}-${s.submitted_at ?? ""}`;
  if (s.status === "draft" && may.write) {
    return (
      <div className="flex flex-col gap-3">
        <ActionForm
          key={`review-${at}`}
          action={moveStrategy.bind(null, org, brand, s.id, "in_review")}
          submitLabel="Send for review"
          variant="secondary"
        />
        <Disclosure key={`edit-${at}`} label="Edit draft" openLabel="Close the editor">
          <ActionForm action={editStrategy.bind(null, org, brand, s.id)} submitLabel="Save draft" variant="secondary">
            <Field id={`title-${s.id}`} label="Title">
              <Input id={`title-${s.id}`} name="title" required maxLength={200} defaultValue={s.title} />
            </Field>
            <Field id={`summary-${s.id}`} label="Summary">
              <Textarea id={`summary-${s.id}`} name="summary" required maxLength={20000} rows={6} defaultValue={s.summary} />
            </Field>
            <PillarRows
              id={s.id}
              initial={s.pillars.map((p) => ({
                name: p.name,
                share: p.mix_target_pct === null ? "" : String(p.mix_target_pct),
                description: p.description ?? "",
              }))}
            />
            <StrategyGoalChoices
              goals={choosable}
              idPrefix={s.id}
              checked={s.objective_ids}
              period={{ start: s.period_start, end: s.period_end }}
            />
          </ActionForm>
        </Disclosure>
      </div>
    );
  }
  if (s.status === "in_review" && (may.write || may.approve)) {
    return (
      <div className="flex flex-col gap-3">
        {may.approve && (!mine || s.you_may_self_approve) ? (
          <ActionForm key={`approve-${at}`} action={moveStrategy.bind(null, org, brand, s.id, "approved")} submitLabel="Approve">
            {mine ? <SelfApproveTick id={`self-${s.id}`} note={SELF_APPROVE_NOTE_WROTE} /> : null}
            <Field id={`approve-note-${s.id}`} label="Note (optional)">
              <Input id={`approve-note-${s.id}`} name="note" minLength={3} maxLength={1000} />
            </Field>
          </ActionForm>
        ) : mine ? (
          <p className="text-[0.8125rem] text-fg-muted">You wrote this version: waiting for someone else to approve it.</p>
        ) : null}
        <Disclosure key={`back-${at}`} label="Send back to draft…" openLabel="Keep it in review">
          <ActionForm
            action={moveStrategy.bind(null, org, brand, s.id, "draft")}
            submitLabel="Send back to draft"
            variant="secondary"
          >
            <Field
              id={`return-note-${s.id}`}
              label="What to change"
              hint="Needed when it is someone else's version."
            >
              <Input id={`return-note-${s.id}`} name="note" minLength={3} maxLength={1000} />
            </Field>
          </ActionForm>
        </Disclosure>
      </div>
    );
  }
  if (s.status === "approved" && may.write) {
    return (
      <ActionForm
        action={nextVersion.bind(null, org, brand, s.id)}
        submitLabel="Start the next version"
        variant="secondary"
      />
    );
  }
  return null;
}
