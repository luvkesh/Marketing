import { Disclosure, Field, Input, Select } from "@mos/ui";

import { PromptBox } from "@/components/prompt-box";
import type { BestTime } from "@/lib/best-time";
import { channelLabel, type Entry, formatLabel } from "@/lib/calendar";
import type { ThemeOption } from "@/lib/calendar-work";

import { BestTimeHint } from "./best-time-hint";
import { ThemeSelect } from "./theme-select";

export interface Option {
  id: string;
  label: string;
}

export interface EntryChoices {
  objectives: Option[];
  /** Numbers to track, grouped ("Sales and money", "Website visits"). */
  kpis: { label: string; options: Option[] }[];
  channels: { channel: string; formats: string[] }[];
  campaigns: Option[];
  /** Each approved strategy's themes, with the days it covers: the form offers those of the day. */
  pillars: ThemeOption[];
  audiences: Option[];
  opportunities: Option[];
  /** Per channel, the time of day the business's own posts did best at (or why none). */
  bestTimes?: BestTime[];
}

/** An edit keeps what is already linked choosable, even when it is no longer offered. */
function withCurrent(options: Option[], current: string | null | undefined, label: string): Option[] {
  if (!current || options.some((o) => o.id === current)) return options;
  return [...options, { id: current, label }];
}

/** The fields of the plan and edit forms; `e` fills them in for an edit. */
export function EntryFields({
  idPrefix,
  choices,
  e,
  start,
}: {
  idPrefix: string;
  choices: EntryChoices;
  e?: Entry;
  /** A new entry's topic, day and time, when another page suggests them (festivals). */
  start?: { topic: string; date: string; time?: string };
}) {
  const id = (name: string) => `${idPrefix}-${name}`;
  const optional = (name: string, label: string, options: Option[], value: string | null | undefined, hint?: string) => (
    <Field id={id(name)} label={label} hint={hint}>
      <Select id={id(name)} name={name} defaultValue={value ?? ""}>
        <option value="">None</option>
        {options.map((o) => (
          <option key={o.id} value={o.id}>
            {o.label}
          </option>
        ))}
      </Select>
    </Field>
  );
  return (
    <>
      <Field id={id("topic")} label="Topic">
        <Input id={id("topic")} name="topic" required maxLength={300} defaultValue={e?.topic ?? start?.topic} />
      </Field>
      {/* Side by side only when the form itself has room: a native date or time field cuts off its
          year or "AM" in a narrower column (a 360px phone). */}
      <div className="@container">
        <div className="grid grid-cols-1 gap-3 @[24rem]:grid-cols-2">
          <Field id={id("date")} label="Day">
            <Input id={id("date")} name="date" type="date" required defaultValue={e?.planned_local.slice(0, 10) ?? start?.date} />
          </Field>
          <Field id={id("time")} label="Time" hint="The brand's time zone.">
            <Input id={id("time")} name="time" type="time" required defaultValue={e ? e.planned_local.slice(11, 16) : (start?.time ?? "10:00")} />
          </Field>
        </div>
      </div>
      <Field id={id("placement")} label="Channel and format">
        <Select id={id("placement")} name="placement" required defaultValue={e ? `${e.channel}/${e.format}` : ""}>
          <option value="" disabled>
            Choose…
          </option>
          {choices.channels.map((c) => (
            <optgroup key={c.channel} label={channelLabel(c.channel)}>
              {c.formats.map((f) => (
                <option key={f} value={`${c.channel}/${f}`}>
                  {channelLabel(c.channel)} {formatLabel(f).toLowerCase()}
                </option>
              ))}
            </optgroup>
          ))}
        </Select>
      </Field>
      {choices.bestTimes?.length ? <BestTimeHint times={choices.bestTimes} placementId={id("placement")} timeId={id("time")} /> : null}
      <Field id={id("objective")} label="Goal it serves">
        <Select id={id("objective")} name="objective_id" required defaultValue={e?.objective_id ?? ""}>
          <option value="" disabled>
            Choose…
          </option>
          {withCurrent(choices.objectives, e?.objective_id, "The linked goal").map((o) => (
            <option key={o.id} value={o.id}>
              {o.label}
            </option>
          ))}
        </Select>
      </Field>
      <Field id={id("kpi")} label="Number that shows if it worked">
        <Select id={id("kpi")} name="kpi_key" required defaultValue={e?.kpi_key ?? ""}>
          <option value="" disabled>
            Choose…
          </option>
          {choices.kpis.map((g) => (
            <optgroup key={g.label} label={g.label}>
              {g.options.map((k) => (
                <option key={k.id} value={k.id}>
                  {k.label}
                </option>
              ))}
            </optgroup>
          ))}
        </Select>
      </Field>
      <Disclosure keepMounted label="Brief, campaign, theme, customer group and idea" openLabel="Hide the extra details">
        <div className="flex flex-col gap-4">
          <PromptBox
            purpose="post"
            id={id("brief")}
            name="brief"
            label="Brief"
            hint="What the post should say, in a few lines."
            maxLength={10000}
            defaultValue={e?.brief ?? ""}
          />
          {optional(
            "campaign_id",
            "Campaign",
            withCurrent(choices.campaigns, e?.campaign_id, "The linked campaign"),
            e?.campaign_id,
            "The day must be inside its dates.",
          )}
          <ThemeSelect
            id={id("pillar_key")}
            dateId={id("date")}
            options={choices.pillars}
            value={e?.pillar_key}
            currentLabel={choices.pillars.find((p) => p.id === e?.pillar_key)?.label}
          />
          {optional(
            "audience_segment_id",
            "Customer group",
            withCurrent(choices.audiences, e?.audience_segment_id, "The linked customer group"),
            e?.audience_segment_id,
          )}
          {optional(
            "opportunity_id",
            "Idea",
            withCurrent(choices.opportunities, e?.opportunity_id, "The linked idea"),
            e?.opportunity_id,
          )}
        </div>
      </Disclosure>
    </>
  );
}
