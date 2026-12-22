"use client";

import { Disclosure, Field, Input, Select, Textarea } from "@mos/ui";
import { useState } from "react";

import { BASIS_LABEL, LICENCE_BASES, LICENCE_FIELDS } from "@/lib/assets";

/**
 * The fields of "Record the right to use": only those the chosen way needs, worded for it
 * ("Which AI made it" for a picture made with AI; the licensor and terms for a licence).
 */
export function LicenceFields() {
  const [basis, setBasis] = useState<string>("owned");
  const fields = LICENCE_FIELDS[basis] ?? LICENCE_FIELDS.owned;
  return (
    <>
      <Field id="lic-basis" label="How you have the right">
        <Select id="lic-basis" name="basis" value={basis} onChange={(e) => setBasis(e.target.value)}>
          {LICENCE_BASES.map((b) => (
            <option key={b} value={b}>
              {BASIS_LABEL[b] ?? b}
            </option>
          ))}
        </Select>
      </Field>
      {fields?.licensor ? (
        <Field id="lic-licensor" label={fields.licensor.label} hint={fields.licensor.hint}>
          <Input id="lic-licensor" name="licensor" maxLength={200} required={fields.licensor.required} />
        </Field>
      ) : null}
      {fields?.terms ? (
        <Field id="lic-terms" label={fields.terms.label}>
          <Textarea id="lic-terms" name="terms" maxLength={4000} rows={3} required={fields.terms.required} />
        </Field>
      ) : null}
      {fields?.dates ? (
        <div className="grid grid-cols-2 gap-3">
          <Field id="lic-starts" label="Starts on">
            <Input id="lic-starts" name="starts_on" type="date" />
          </Field>
          <Field id="lic-expires" label="Last day">
            <Input id="lic-expires" name="expires_on" type="date" />
          </Field>
        </div>
      ) : null}
      <Disclosure label="More details" openLabel="Fewer details" keepMounted>
        <div className="flex flex-col gap-4">
          <Field id="lic-scope" label="Where it may be used (optional)">
            <Input id="lic-scope" name="scope" maxLength={1000} placeholder="e.g. social and web, India" />
          </Field>
          <Field id="lic-source" label="Source link (optional)">
            <Input id="lic-source" name="source_url" type="url" maxLength={2000} />
          </Field>
          <Field id="lic-reference" label="Reference (optional)">
            <Input id="lic-reference" name="reference" maxLength={200} />
          </Field>
        </div>
      </Disclosure>
    </>
  );
}
