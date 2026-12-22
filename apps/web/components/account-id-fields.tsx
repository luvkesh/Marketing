"use client";

import { Field, Input, Select } from "@mos/ui";
import { useState } from "react";

import { accountIdHint, platformLabel } from "@/lib/integrations";

/** The platform and Account ID of "Connect an account by its ID": the hint under the ID
 * follows the platform chosen (SES's format only for SES, any ID for practice accounts). */
export function AccountIdFields({ platforms }: { platforms: readonly string[] }) {
  const [platform, setPlatform] = useState(platforms[0] ?? "");
  return (
    <>
      <Field id="platform" label="Platform">
        <Select id="platform" name="platform" value={platform} onChange={(e) => setPlatform(e.target.value)}>
          {platforms.map((p) => (
            <option key={p} value={p}>
              {platformLabel(p)}
            </option>
          ))}
        </Select>
      </Field>
      <Field id="display_name" label="Display name" hint="What you call it here, for example Main Instagram.">
        <Input id="display_name" name="display_name" required maxLength={200} />
      </Field>
      <Field id="account_ref" label="Account ID" hint={accountIdHint(platform)}>
        <Input id="account_ref" name="account_ref" required maxLength={200} pattern="[A-Za-z0-9._:@\-]+" />
      </Field>
    </>
  );
}
