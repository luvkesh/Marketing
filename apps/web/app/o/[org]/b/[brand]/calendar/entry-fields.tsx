import { Field, Input, Select, Textarea } from "@mos/ui";

import { channelLabel, type Entry, formatLabel } from "@/lib/calendar";

export interface Option {
  id: string;
  label: string;
}

export interface EntryChoices {
  objectives: Option[];
  kpis: Option[];
  channels: { channel: string; formats: string[] }[];
  campaigns: Option[];
  pillars: Option[];
  audiences: Option[];
  opportunities: Option[];
}

/** An edit keeps what is already linked choosable, even when it is no longer offered. */
function withCurrent(options: Option[], current: string | null | undefined, label: string): Option[] {
  if (!current || options.some((o) => o.id === current)) return options;
  return [...options, { id: current, label }];
}

/** The fields of the plan and edit forms; `e` fills them in for an edit. */
export function EntryFields({ idPrefix, choices, e }: { idPrefix: string; choices: EntryChoices; e?: Entry }) {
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
        <Input id={id("topic")} name="topic" required maxLength={300} defaultValue={e?.topic} />
      </Field>
      <Field id={id("brief")} label="Brief">
        <Textarea id={id("brief")} name="brief" maxLength={10000} defaultValue={e?.brief ?? ""} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field id={id("date")} label="Day">
          <Input id={id("date")} name="date" type="date" required defaultValue={e?.planned_local.slice(0, 10)} />
        </Field>
        <Field id={id("time")} label="Time" hint="The brand's time zone.">
          <Input id={id("time")} name="time" type="time" required defaultValue={e ? e.planned_local.slice(11, 16) : "10:00"} />
        </Field>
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
      <Field id={id("objective")} label="Objective it serves">
        <Select id={id("objective")} name="objective_id" required defaultValue={e?.objective_id ?? ""}>
          <option value="" disabled>
            Choose…
          </option>
          {withCurrent(choices.objectives, e?.objective_id, "The linked objective").map((o) => (
            <option key={o.id} value={o.id}>
              {o.label}
            </option>
          ))}
        </Select>
      </Field>
      <Field id={id("kpi")} label="KPI that judges it">
        <Select id={id("kpi")} name="kpi_key" required defaultValue={e?.kpi_key ?? ""}>
          <option value="" disabled>
            Choose…
          </option>
          {choices.kpis.map((k) => (
            <option key={k.id} value={k.id}>
              {k.label}
            </option>
          ))}
        </Select>
      </Field>
      {optional(
        "campaign_id",
        "Campaign",
        withCurrent(choices.campaigns, e?.campaign_id, "The linked campaign"),
        e?.campaign_id,
        "The day must be inside its dates.",
      )}
      {optional(
        "pillar_key",
        "Content pillar",
        withCurrent(choices.pillars, e?.pillar_key, e?.pillar_key ?? ""),
        e?.pillar_key,
        "From the approved strategy covering the day.",
      )}
      {optional("audience_segment_id", "Audience", withCurrent(choices.audiences, e?.audience_segment_id, "The linked audience"), e?.audience_segment_id)}
      {optional(
        "opportunity_id",
        "Opportunity",
        withCurrent(choices.opportunities, e?.opportunity_id, "The linked opportunity"),
        e?.opportunity_id,
      )}
    </>
  );
}
