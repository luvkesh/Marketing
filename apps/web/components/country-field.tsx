"use client";

import { Field, Select } from "@mos/ui";
import { useState } from "react";

import { callingCode, numberLocale } from "@/lib/countries";
import { fill } from "@/lib/i18n";

/**
 * The business's country with what it changes (number grouping, the calling code a bare phone
 * number gets) worked out for the country chosen in the list, not only the saved one.
 * Texts come in with `{number}` and `{code}` left in, for the page's language.
 */
export function CountryField({
  label,
  defaultCountry,
  choices,
  example,
  hint,
  hintUnknown,
}: {
  label: string;
  defaultCountry: string;
  choices: readonly { code: string; name: string }[];
  example: string;
  hint: string;
  hintUnknown: string;
}) {
  const [country, setCountry] = useState(defaultCountry);
  const code = callingCode(country);
  return (
    <>
      <p className="text-sm text-fg-muted" data-testid="number-example">
        {fill(example, { number: (100000).toLocaleString(numberLocale(country)) })}
      </p>
      <Field id="country" label={label} hint={code ? fill(hint, { code }) : hintUnknown}>
        <Select
          id="country"
          name="country"
          value={country}
          onChange={(e) => setCountry(e.target.value)}
          className="max-w-xs"
        >
          {choices.map((c) => (
            <option key={c.code} value={c.code}>
              {c.name}
            </option>
          ))}
        </Select>
      </Field>
    </>
  );
}
