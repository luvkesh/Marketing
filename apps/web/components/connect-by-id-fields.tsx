"use client";

import { Field, Input, Select } from "@mos/ui";
import { useState } from "react";

/**
 * The platform and Account ID fields of "Connect an account by its ID": the Account ID
 * hint follows the platform picked, so it never shows another platform's form.
 */
export function ConnectByIdFields({
  options,
}: {
  options: readonly { platform: string; label: string; hint: string }[];
}) {
  const [platform, setPlatform] = useState(options[0]?.platform ?? "");
  const hint = options.find((o) => o.platform === platform)?.hint;
  return (
    <>
      <Field id="platform" label="Platform">
        <Select id="platform" name="platform" value={platform} onChange={(e) => setPlatform(e.target.value)}>
          {options.map((o) => (
            <option key={o.platform} value={o.platform}>
              {o.label}
            </option>
          ))}
        </Select>
      </Field>
      <Field id="display_name" label="Display name" hint="What you call it here, for example Main Instagram.">
        <Input id="display_name" name="display_name" required maxLength={200} />
      </Field>
      <Field id="account_ref" label="Account ID" hint={hint}>
        <Input id="account_ref" name="account_ref" required maxLength={200} pattern="[A-Za-z0-9._:@\-]+" />
      </Field>
    </>
  );
}
