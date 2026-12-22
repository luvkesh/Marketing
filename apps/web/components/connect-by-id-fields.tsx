"use client";

import { Field, Input, Select } from "@mos/ui";
import { useEffect, useRef, useState } from "react";

/**
 * The platform and Account ID fields of "Connect an account by its ID": the Account ID
 * hint follows the platform picked, so it never shows another platform's form. The form
 * resets after a connect, so the picked platform and its hint follow the reset too (w1 #7).
 */
export function ConnectByIdFields({
  options,
}: {
  options: readonly { platform: string; label: string; hint: string }[];
}) {
  const [platform, setPlatform] = useState(options[0]?.platform ?? "");
  const hint = options.find((o) => o.platform === platform)?.hint;
  const select = useRef<HTMLSelectElement>(null);
  const first = options[0]?.platform ?? "";
  useEffect(() => {
    const form = select.current?.form;
    if (!form) return;
    // The reset event fires before the fields go back to their first values.
    const reset = () => window.setTimeout(() => setPlatform(first), 0);
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, [first]);
  return (
    <>
      <Field id="platform" label="Platform">
        <Select ref={select} id="platform" name="platform" value={platform} onChange={(e) => setPlatform(e.target.value)}>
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
