"use client";

import { Button, Field, FieldGroup, InlineAlert, Input, OptionTiles, Segmented, Select, Textarea } from "@mos/ui";
import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, useTransition } from "react";

import { Art } from "@/components/art";
import { CAMPAIGN_TYPES, type CampaignType } from "@/lib/campaigns";
import { dayLabel } from "@/lib/periods";
import {
  blankPart,
  MAX_PARTS,
  type PartDraft,
  SCHEDULES,
  type SeriesPreview,
  STARTERS,
  STORIES,
  toPart,
  postWhen,
  WEEKDAYS,
} from "@/lib/post-series";
import { startingKpi } from "@/lib/inspirations";
import { callAction } from "@/lib/recovery";

import { addFollowUp, createSeries, type MadeState, previewFollowUp, previewSeries } from "./actions";

interface Option {
  id: string;
  label: string;
}

export interface CreatorChoices {
  /** Active goals, each with the number its posts start on (lib/inspirations.ts goalKpi). */
  objectives: (Option & { kpi: string })[];
  kpiGroups: { label: string; items: Option[] }[];
  channels: (Option & { formats: Option[] })[];
}

interface FollowUp {
  id: string;
  name: string;
  hasGoal: boolean;
  series: string[];
  theme: string;
  startDate: string;
}

export function Creator({ org, brand, choices, followUp }: { org: string; brand: string; choices: CreatorChoices; followUp: FollowUp | null }) {
  const first = STARTERS[0]!;
  const [starter, setStarter] = useState<string | null>(followUp ? null : first.key);
  const [name, setName] = useState(followUp ? "" : first.name);
  const [type, setType] = useState<CampaignType>(first.campaignType);
  const [description, setDescription] = useState("");
  const [goal, setGoal] = useState(choices.objectives[0]?.id ?? "");
  // Posts start on the chosen goal's number (its main target, else its kind's), as posts made
  // in the Studio do; the person can pick another.
  const all = choices.kpiGroups.flatMap((g) => g.items);
  const kpiFor = (id: string) => startingKpi(choices.objectives.find((o) => o.id === id)?.kpi, all);
  const [kpi, setKpi] = useState(() => kpiFor(choices.objectives[0]?.id ?? ""));
  const chooseGoal = (id: string) => {
    setGoal(id);
    setKpi(kpiFor(id));
  };
  const [parts, setParts] = useState<PartDraft[]>(
    followUp
      ? [
          blankPart({
            name: "Follow-up",
            theme: followUp.theme,
            story: "explainer",
            kind: "every_n_days",
            every: "2",
            count: "7",
            format: "reel",
          }),
        ]
      : first.parts,
  );
  const [preview, setPreview] = useState<SeriesPreview | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [error, setError] = useState<{
    text: string;
    details?: string[];
  } | null>(null);
  const [made, setMade] = useState<MadeState | null>(null);
  const [pending, start] = useTransition();
  const base = `/o/${org}/b/${brand}`;
  const needGoal = !followUp || !followUp.hasGoal;

  const pick = (key: string) => {
    const s = STARTERS.find((x) => x.key === key)!;
    setStarter(key);
    setName(s.name);
    setType(s.campaignType);
    setParts(s.parts.map((p) => ({ ...p })));
    setPreview(null);
    setMade(null);
  };
  // A series named after the campaign (as the weekly example is) follows the campaign's new
  // name, and so does a theme that is the campaign's name: "Foodie Friday" never stays on a
  // campaign the person named differently.
  const rename = (next: string) => {
    const old = name.trim();
    setName(next);
    if (!old) return;
    setParts((ps) =>
      ps.map((p) => ({
        ...p,
        name: p.name.trim() === old ? next : p.name,
        theme: p.theme.trim() === old ? next : p.theme,
      })),
    );
    setPreview(null);
  };
  const change = (i: number, over: Partial<PartDraft>) => {
    setParts((ps) => ps.map((p, k) => (k === i ? { ...p, ...over } : p)));
    setPreview(null);
  };

  const request = () => {
    const built = parts.map(toPart);
    const found = built.flatMap((b, i) => b.problems.map((p) => (parts.length > 1 ? `Series ${i + 1}: ${p}` : p)));
    if (!followUp && !name.trim()) found.unshift("Give the campaign a name.");
    if (needGoal && (!goal || !kpi)) found.unshift("Choose the goal the posts serve and the number that judges them.");
    setProblems(found);
    return found.length ? null : built.map((b) => b.part);
  };

  const show = () => {
    const ps = request();
    if (!ps) return;
    setError(null);
    start(async () => {
      const r = await callAction(
        () =>
          followUp
            ? previewFollowUp(org, brand, followUp.id, {
                part: ps[0]!,
                ...(needGoal ? { objective_id: goal, kpi_key: kpi } : {}),
              })
            : previewSeries(org, brand, {
                name: name.trim(),
                campaign_type: type,
                description: description.trim() || null,
                objective_id: goal,
                kpi_key: kpi,
                parts: ps,
              }),
        (text) => setError({ text }),
      );
      if (!r) return;
      if (r.error) setError({ text: r.error, details: r.details });
      setPreview(r.preview ?? null);
    });
  };

  const plan = () => {
    const ps = request();
    if (!ps) return;
    setError(null);
    start(async () => {
      // A page left open across an app update reloads into the new one.
      const r = await callAction(
        () =>
          followUp
            ? addFollowUp(org, brand, followUp.id, {
                part: ps[0]!,
                ...(needGoal ? { objective_id: goal, kpi_key: kpi } : {}),
              })
            : createSeries(org, brand, {
                name: name.trim(),
                campaign_type: type,
                description: description.trim() || null,
                objective_id: goal,
                kpi_key: kpi,
                parts: ps,
              }),
        (text) => setError({ text }),
      );
      if (!r) return;
      if (r.error) setError({ text: r.error, details: r.details });
      else {
        setMade(r);
        setPreview(null);
      }
    });
  };

  if (made?.ok) {
    return (
      <div className="flex max-w-3xl flex-col gap-4">
        <InlineAlert tone="success" title={made.ok}>
          {made.posts === 1 ? "1 post is" : `${made.posts} posts are`} on the Calendar as planned posts. Nothing is written or published yet: open a
          post to have the AI writer make it, then it is checked and approved by someone else as usual.
          {made.leftOut?.length ? ` Left out: ${made.leftOut.join(" ")}` : ""}
          {made.notes?.length ? ` ${made.notes.join(" ")}` : ""}
        </InlineAlert>
        <div className="flex flex-wrap gap-3">
          <Button asChild>
            <Link href={`${base}/calendar`}>See them on the Calendar</Link>
          </Button>
          <Button asChild variant="secondary">
            <Link href={`${base}/campaigns`}>Back to Campaigns</Link>
          </Button>
          {made.campaignId ? (
            <Button asChild variant="secondary">
              <Link href={`${base}/campaigns/creator?campaign=${made.campaignId}`}>Add a follow-up series</Link>
            </Button>
          ) : null}
        </div>
      </div>
    );
  }

  const count = preview?.post_count ?? 0;
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_26rem]">
      <div className="flex min-w-0 flex-col gap-6">
        {followUp ? (
          followUp.series.length ? (
            <p className="text-sm text-fg-muted">Already in this campaign: {followUp.series.join(", ")}.</p>
          ) : null
        ) : (
          <section aria-labelledby="starters" className="flex flex-col gap-3">
            <h2 id="starters" className="text-[1.0625rem] font-semibold">
              Start from an example
            </h2>
            <div className="camp-starters">
              {STARTERS.map((s) => (
                <button key={s.key} type="button" className="camp-starter" aria-pressed={starter === s.key} onClick={() => pick(s.key)}>
                  <Art name={s.art} size={44} />
                  <span>
                    <span className="camp-starter-name">{s.label}</span>
                    <span className="camp-starter-hint">{s.hint}</span>
                  </span>
                </button>
              ))}
            </div>
          </section>
        )}

        {followUp ? null : (
          <FieldGroup title="The campaign" description="Its dates come from its posts." icon={<Art name="rocket" size={48} />}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field id="series-name" label="Name">
                <Input id="series-name" value={name} maxLength={200} onChange={(e) => rename(e.target.value)} />
              </Field>
              <Field id="series-type" label="Type">
                <Select id="series-type" value={type} onChange={(e) => setType(e.target.value as CampaignType)}>
                  {CAMPAIGN_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <Field id="series-description" label="Description" hint="Optional.">
              <Textarea id="series-description" value={description} maxLength={5000} onChange={(e) => setDescription(e.target.value)} />
            </Field>
          </FieldGroup>
        )}

        {needGoal ? (
          <FieldGroup
            title="What it is for"
            description="Every post serves this goal and is judged by this number."
            icon={<Art name="target" size={48} />}
          >
            {choices.objectives.length === 0 ? (
              <p className="text-sm">
                Add a goal first on{" "}
                <Link href={`${base}/objectives`} className="font-medium text-accent-strong hover:underline">
                  Goals
                </Link>
                .
              </p>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2">
                <Field id="series-goal" label="Goal">
                  <Select id="series-goal" value={goal} onChange={(e) => chooseGoal(e.target.value)}>
                    {choices.objectives.map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.label}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="series-kpi" label="Number that shows it works">
                  <Select id="series-kpi" value={kpi} onChange={(e) => setKpi(e.target.value)}>
                    {choices.kpiGroups.map((g) => (
                      <optgroup key={g.label} label={g.label}>
                        {g.items.map((k) => (
                          <option key={k.id} value={k.id}>
                            {k.label}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </Select>
                </Field>
              </div>
            )}
          </FieldGroup>
        ) : null}

        {parts.map((p, i) => (
          <PartForm
            key={i}
            i={i}
            p={p}
            total={parts.length}
            followsOn={i > 0 || Boolean(followUp?.series.length)}
            campaignStart={i === 0 && followUp && !followUp.series.length ? followUp.startDate : null}
            channels={choices.channels}
            onChange={(over) => change(i, over)}
            onRemove={() => {
              setParts((ps) => ps.filter((_, k) => k !== i));
              setPreview(null);
            }}
          />
        ))}
        {!followUp && parts.length < MAX_PARTS ? (
          <div>
            <Button
              type="button"
              variant="secondary"
              onClick={() => {
                const last = parts.at(-1);
                setParts((ps) => [
                  ...ps,
                  blankPart({
                    name: "Follow-up",
                    theme: last?.theme ?? "",
                    channel: last?.channel ?? "instagram",
                    format: last?.format ?? "post",
                  }),
                ]);
                setPreview(null);
              }}
            >
              <Plus aria-hidden className="size-4" />
              Add a follow-up series
            </Button>
          </div>
        ) : null}
      </div>

      <aside aria-labelledby="posts-heading" className="flex min-w-0 flex-col gap-4 xl:sticky xl:top-20 xl:self-start">
        <section className="camp-new flex flex-col gap-4">
          <div className="camp-new-head !mb-0">
            <Art name="calendar" size={44} />
            <div>
              <h2 id="posts-heading" className="text-[1.0625rem] font-semibold">
                The posts
              </h2>
              <p className="text-[0.8125rem] text-fg-muted">See every day and topic before anything is planned.</p>
            </div>
          </div>
          {problems.length ? (
            <InlineAlert tone="warning" title="A few things to fix">
              <ul className="list-disc pl-4">
                {problems.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </InlineAlert>
          ) : null}
          {error ? (
            <InlineAlert tone="danger" title={error.text}>
              {error.details?.length ? error.details.join(" ") : null}
            </InlineAlert>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="secondary" onClick={show} disabled={pending}>
              {pending && !preview ? "Working out the days…" : "Show the posts"}
            </Button>
            <Button type="button" onClick={plan} disabled={pending || !preview}>
              {preview ? `Plan ${count === 1 ? "1 post" : `${count} posts`}` : "Plan the posts"}
            </Button>
          </div>
          {!preview && !pending ? (
            // Why "Plan the posts" waits: the person sees the days before anything is planned.
            <p className="text-[0.8125rem] text-fg-muted">Press Show the posts first to see the days. After any change, show them again.</p>
          ) : null}
          {preview ? (
            <div className="flex flex-col gap-5">
              <p className="text-[0.8125rem] text-fg-muted">
                Times are in your business&apos;s time zone ({preview.timezone}
                ).
              </p>
              {preview.parts.map((part) => (
                <div key={part.name} className="flex flex-col gap-2">
                  <h3 className="text-[0.9375rem] font-semibold">
                    {part.name} · {part.posts.length === 1 ? "1 post" : `${part.posts.length} posts`}
                  </h3>
                  <ol className="camp-posts" aria-label={`Posts of ${part.name}`}>
                    {part.posts.map((x) => (
                      <li key={x.number} className="camp-post">
                        <span className="camp-post-number">{x.number}</span>
                        <span className="camp-post-when">{postWhen(x.planned_local, preview.timezone)}</span>
                        <span className="camp-post-topic">{x.topic}</span>
                        <details>
                          <summary>What the AI writer is told</summary>
                          <p>{x.brief}</p>
                        </details>
                      </li>
                    ))}
                  </ol>
                  {part.left_out.length ? <p className="text-[0.8125rem] text-fg-muted">Left out: {part.left_out.join(" ")}</p> : null}
                </div>
              ))}
            </div>
          ) : (
            <p className="text-[0.8125rem] text-fg-muted">
              Each post goes on the Calendar as a planned post with notes on its place in the story. Your AI writer makes each one from those notes,
              and nothing goes out without the usual checks and someone else&apos;s approval.
            </p>
          )}
        </section>
      </aside>
    </div>
  );
}

function PartForm({
  i,
  p,
  total,
  followsOn,
  campaignStart,
  channels,
  onChange,
  onRemove,
}: {
  i: number;
  p: PartDraft;
  total: number;
  followsOn: boolean;
  campaignStart: string | null;
  channels: CreatorChoices["channels"];
  onChange: (over: Partial<PartDraft>) => void;
  onRemove: () => void;
}) {
  const id = (n: string) => `part-${i}-${n}`;
  const formats = channels.find((c) => c.id === p.channel)?.formats ?? [];
  const story = STORIES.find((s) => s.value === p.story)!;
  const repeating = p.kind === "daily" || p.kind === "weekly" || p.kind === "every_n_days";
  return (
    <FieldGroup
      title={total > 1 ? `Series ${i + 1}${p.name ? `: ${p.name}` : ""}` : "The series of posts"}
      description={story.hint}
      icon={<Art name={story.art} size={48} />}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id={id("name")} label="Series name" hint="Optional, e.g. Teasers.">
          <Input id={id("name")} value={p.name} maxLength={200} onChange={(e) => onChange({ name: e.target.value })} />
        </Field>
        <Field id={id("theme")} label="What it is about" hint="Each post's title starts with it.">
          <Input id={id("theme")} value={p.theme} maxLength={200} onChange={(e) => onChange({ theme: e.target.value })} />
        </Field>
      </div>
      <OptionTiles
        name={id("story")}
        legend="The story the posts tell"
        value={p.story}
        onValueChange={(v) => onChange(v === "before_events" ? { story: "before_events", kind: "events" } : { story: v as PartDraft["story"] })}
        options={STORIES.map((s) => ({
          value: s.value,
          label: s.label,
          hint: s.hint,
          icon: <Art name={s.art} size={40} />,
        }))}
      />
      <Segmented
        name={id("kind")}
        legend="When the posts go out"
        value={p.kind}
        onValueChange={(v) => onChange({ kind: v as PartDraft["kind"] })}
        options={SCHEDULES.map((s) => ({
          value: s.value,
          label: s.label,
          disabled: p.story === "before_events" && s.value !== "events",
        }))}
      />

      {p.kind === "weekly" ? (
        <div className="flex flex-col gap-2">
          <span className="text-[0.8125rem] font-medium">On</span>
          <div className="mos-segmented flex-wrap" role="group" aria-label="Days of the week">
            {WEEKDAYS.map((d, n) => (
              <button
                key={d}
                type="button"
                aria-pressed={p.weekdays.includes(n)}
                onClick={() =>
                  onChange({
                    weekdays: p.weekdays.includes(n) ? p.weekdays.filter((x) => x !== n) : [...p.weekdays, n],
                  })
                }
              >
                {d.slice(0, 3)}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {repeating ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field id={id("start")} label="First day" hint={
              followsOn
                ? "Empty: the day after the series before."
                : campaignStart
                  ? `Empty: from the campaign's first day, ${dayLabel(campaignStart)} (or today, once that has passed).`
                  : "Empty: from today."
            }>
            <Input id={id("start")} type="date" value={p.start} onChange={(e) => onChange({ start: e.target.value })} />
          </Field>
          {p.kind === "weekly" ? (
            <Field id={id("every")} label="Every how many weeks">
              <Input id={id("every")} type="number" min={1} max={60} value={p.every} onChange={(e) => onChange({ every: e.target.value })} />
            </Field>
          ) : p.kind === "every_n_days" ? (
            <Field id={id("every")} label="Every how many days">
              <Input id={id("every")} type="number" min={1} max={60} value={p.every} onChange={(e) => onChange({ every: e.target.value })} />
            </Field>
          ) : null}
          <Field id={id("count")} label="How many posts" hint="Or an end day, whichever comes first.">
            <Input id={id("count")} type="number" min={1} max={60} value={p.count} onChange={(e) => onChange({ count: e.target.value })} />
          </Field>
          <Field id={id("end")} label="Last day" hint="Optional.">
            <Input id={id("end")} type="date" value={p.end} onChange={(e) => onChange({ end: e.target.value })} />
          </Field>
        </div>
      ) : null}

      {p.kind === "dates" ? (
        <Field id={id("dates")} label="Dates" hint="One per line or separated by commas: 28/03/2027 or 2027-03-28.">
          <Textarea id={id("dates")} value={p.dates} rows={4} onChange={(e) => onChange({ dates: e.target.value })} />
        </Field>
      ) : null}

      {p.kind === "events" ? (
        <>
          <Field
            id={id("events")}
            label="The events, one per line"
            hint="The date, the start time, then the name. Paste a fixture list, e.g. 28/03/2027 19:30 Mumbai Indians vs Chennai Super Kings."
          >
            <Textarea id={id("events")} value={p.events} rows={6} onChange={(e) => onChange({ events: e.target.value })} />
          </Field>
          <Field id={id("lead")} label="Hours before each event">
            <Input
              id={id("lead")}
              type="number"
              min={0}
              max={72}
              className="max-w-32"
              value={p.lead}
              onChange={(e) => onChange({ lead: e.target.value })}
            />
          </Field>
        </>
      ) : (
        <Field id={id("time")} label="Time of day">
          <Input id={id("time")} type="time" className="max-w-40" value={p.time} onChange={(e) => onChange({ time: e.target.value })} />
        </Field>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <Field id={id("channel")} label="Where">
          <Select
            id={id("channel")}
            value={p.channel}
            onChange={(e) =>
              onChange({
                channel: e.target.value,
                format: channels.find((c) => c.id === e.target.value)?.formats[0]?.id ?? "",
              })
            }
          >
            {channels.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field id={id("format")} label="As">
          <Select id={id("format")} value={p.format} onChange={(e) => onChange({ format: e.target.value })}>
            {formats.map((f) => (
              <option key={f.id} value={f.id}>
                {f.label}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <Field id={id("notes")} label="What the AI writer should know" hint="Optional: the dish of the week, the product, the offer, the tone.">
        <Textarea id={id("notes")} value={p.notes} maxLength={2000} onChange={(e) => onChange({ notes: e.target.value })} />
      </Field>
      <Field id={id("ideas")} label="An idea for each post" hint="Optional, one per line in order. Leave a line empty to let the story decide.">
        <Textarea id={id("ideas")} value={p.ideas} rows={4} onChange={(e) => onChange({ ideas: e.target.value })} />
      </Field>
      {total > 1 ? (
        <div>
          <Button type="button" variant="secondary" onClick={onRemove}>
            <Trash2 aria-hidden className="size-4" />
            Remove this series
          </Button>
        </div>
      ) : null}
    </FieldGroup>
  );
}
