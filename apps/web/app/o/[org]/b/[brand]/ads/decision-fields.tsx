import { Field, Input, Select, Textarea } from "@mos/ui";

import { MoreFields } from "@/components/more-fields";
import { DIRECTIONS } from "@/lib/ads";
import { kpiName } from "@/lib/kpi-names";

/**
 * Why, on what data and expecting what: every launch and change of a paid campaign says so.
 * The numbers it is based on are filled in for you and wait behind "Based on which numbers".
 * With `kpis` (what the campaign's own numbers give) the expected number is picked from a
 * list; a new `kpi` (the draft form's "Number that judges it") resets it and its data refs.
 */
export function DecisionFields({
  prefix = "",
  kpi,
  refs,
  kpis,
}: {
  prefix?: string;
  kpi: string;
  refs: string;
  kpis?: readonly string[];
}) {
  const id = (name: string) => `${prefix}${name}`;
  // A plain group, not a framed box: it sits inside a card (no box inside a box).
  return (
    <fieldset className="flex flex-col gap-3 border-0 p-0">
      <legend className="mb-3 text-sm font-medium">The decision and what it should do</legend>
      <Field id={id("rationale")} label="Why" hint="What you saw and why this should help, in a sentence or two.">
        <Textarea id={id("rationale")} name={id("rationale")} required minLength={10} maxLength={2000} rows={2} />
      </Field>
      {/* Aligned to the top: a hint under one field must not lift the others' labels and inputs. */}
      <div className="grid items-start gap-3 sm:grid-cols-2 @[52rem]/main:grid-cols-4">
        {kpis?.length ? (
          <Field id={id("kpi_key")} label="Expected: number">
            <Select key={kpi} id={id("kpi_key")} name={id("kpi_key")} defaultValue={kpis.includes(kpi) ? kpi : kpis[0]}>
              {kpis.map((k) => (
                <option key={k} value={k}>
                  {kpiName(k, k.toUpperCase())}
                </option>
              ))}
            </Select>
          </Field>
        ) : (
          <Field id={id("kpi_key")} label="Expected: number" hint="Short name, such as cpc.">
            <Input id={id("kpi_key")} name={id("kpi_key")} required maxLength={80} defaultValue={kpi} />
          </Field>
        )}
        <Field id={id("direction")} label="Expected: it">
          <Select id={id("direction")} name={id("direction")} defaultValue="decrease">
            {DIRECTIONS.map((d) => (
              <option key={d.value} value={d.value}>
                {d.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field id={id("by")} label="Expected: by or to" hint="A percent for up or down, the value otherwise (for a cost, an amount in the campaign's currency).">
          <Input id={id("by")} name={id("by")} required maxLength={20} inputMode="decimal" />
        </Field>
        <Field id={id("within_days")} label="Expected: within days">
          <Input id={id("within_days")} name={id("within_days")} type="number" min={1} max={90} required defaultValue="7" />
        </Field>
      </div>
      <MoreFields label="Based on which numbers">
        <Field
          id={id("data_refs")}
          label="Based on"
          hint="Filled in for you. Comma separated: kpi:<short name>, spend:<id>, observation:<id>, calculation:<id> or ad_campaign:<id>."
        >
          <Input key={refs} id={id("data_refs")} name={id("data_refs")} required maxLength={2000} defaultValue={refs} />
        </Field>
      </MoreFields>
    </fieldset>
  );
}
