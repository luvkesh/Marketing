import { Disclosure, Field, Input, Select } from "@mos/ui";

import { ROLE_LABEL } from "@/lib/brand-style";
import { AUDIENCE_FIELDS, FIRST_FIELDS, JOURNEY_LABEL, JOURNEY_STAGES, fieldValue } from "@/lib/audiences";

export function AudienceFields({
  id,
  defaults,
}: {
  id: string;
  defaults?: { name: string; description: string | null; journey_stage: string | null; definition: Record<string, unknown> };
}) {
  const field = (f: (typeof AUDIENCE_FIELDS)[number]) => (
    <Field key={f.key} id={`${id}-${f.key}`} label={f.label} hint={f.hint}>
      <Input id={`${id}-${f.key}`} name={f.key} maxLength={1000} defaultValue={defaults ? fieldValue(defaults.definition, f.key) : undefined} />
    </Field>
  );
  return (
    <>
      <Field id={`${id}-name`} label="Name">
        <Input id={`${id}-name`} name="name" required maxLength={200} defaultValue={defaults?.name} />
      </Field>
      <Field id={`${id}-description`} label="Description (optional)">
        <Input id={`${id}-description`} name="description" maxLength={2000} defaultValue={defaults?.description ?? undefined} />
      </Field>
      <Field
        id={`${id}-role`}
        label="Main or niche"
        hint="Main customers are who most posts speak to. Niche customers get posts made for them and always feel welcome."
      >
        <Select id={`${id}-role`} name="role" defaultValue={typeof defaults?.definition.role === "string" ? defaults.definition.role : ""}>
          <option value="">Not set</option>
          <option value="core">{ROLE_LABEL.core}</option>
          <option value="niche">{ROLE_LABEL.niche}</option>
        </Select>
      </Field>
      {AUDIENCE_FIELDS.filter((f) => FIRST_FIELDS.has(f.key)).map((f) => field(f))}
      <Disclosure label="Age, languages, interests and more" openLabel="Hide the extra details" keepMounted>
        <div className="mt-3 flex flex-col gap-4">
          <Field id={`${id}-stage`} label="Where they are on the way to buying">
            <Select id={`${id}-stage`} name="journey_stage" defaultValue={defaults?.journey_stage ?? ""}>
              <option value="">Any</option>
              {JOURNEY_STAGES.map((s) => (
                <option key={s} value={s}>
                  {JOURNEY_LABEL[s]}
                </option>
              ))}
            </Select>
          </Field>
          {AUDIENCE_FIELDS.filter((f) => !FIRST_FIELDS.has(f.key)).map((f) => field(f))}
        </div>
      </Disclosure>
    </>
  );
}
