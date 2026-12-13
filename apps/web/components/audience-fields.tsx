import { Field, Input, Select } from "@mos/ui";

import { AUDIENCE_FIELDS, JOURNEY_STAGES, fieldValue } from "@/lib/audiences";

export function AudienceFields({
  id,
  defaults,
}: {
  id: string;
  defaults?: { name: string; description: string | null; journey_stage: string | null; definition: Record<string, unknown> };
}) {
  return (
    <>
      <Field id={`${id}-name`} label="Name">
        <Input id={`${id}-name`} name="name" required maxLength={200} defaultValue={defaults?.name} />
      </Field>
      <Field id={`${id}-description`} label="Description (optional)">
        <Input id={`${id}-description`} name="description" defaultValue={defaults?.description ?? undefined} />
      </Field>
      <Field id={`${id}-stage`} label="Journey stage">
        <Select id={`${id}-stage`} name="journey_stage" defaultValue={defaults?.journey_stage ?? ""}>
          <option value="">Any</option>
          {JOURNEY_STAGES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
      </Field>
      {AUDIENCE_FIELDS.map((f) => (
        <Field key={f.key} id={`${id}-${f.key}`} label={f.label} hint={f.hint}>
          <Input id={`${id}-${f.key}`} name={f.key} defaultValue={defaults ? fieldValue(defaults.definition, f.key) : undefined} />
        </Field>
      ))}
    </>
  );
}
