"use client";

import { Field, Input, Select } from "@mos/ui";
import { useEffect, useRef, useState } from "react";

import { accountIdHint, platformLabel } from "@/lib/integrations";

/** The platform and Account ID of "Connect an account by its ID": the hint under the ID
 * follows the platform chosen (SES's format only for SES, any ID for practice accounts).
 * The form resets after a connect, so the hint follows the reset too (w1 #7). */
export function AccountIdFields({ platforms }: { platforms: readonly string[] }) {
  const [platform, setPlatform] = useState(platforms[0] ?? "");
  const select = useRef<HTMLSelectElement>(null);
  useEffect(() => {
    const field = select.current;
    const form = field?.form;
    if (!field || !form) return;
    // The reset event fires before the fields go back to their first values.
    const reset = () => window.setTimeout(() => setPlatform(field.value), 0);
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, []);
  return (
    <>
      <Field id="platform" label="Platform">
        <Select
          ref={select}
          id="platform"
          name="platform"
          defaultValue={platforms[0]}
          onChange={(e) => setPlatform(e.target.value)}
        >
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
