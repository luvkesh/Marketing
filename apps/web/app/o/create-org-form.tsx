"use client";

import { Button, Field, InlineAlert, Input, Select } from "@mos/ui";
import { useActionState } from "react";

import { createOrganization, type FormState } from "./actions";

/** With several accounts signed in, `accounts` lists them so the person picks the owner. */
export function CreateOrganizationForm({ accounts = [] }: { accounts?: { slot: number; email: string }[] }) {
  const [state, action, pending] = useActionState<FormState, FormData>(createOrganization, {});
  return (
    <form action={action} className="flex flex-col gap-4">
      {state.error ? <InlineAlert tone="danger" title={state.error} /> : null}
      {accounts.length > 1 ? (
        <Field id="account" label="Owned by" hint="The signed-in account that becomes its owner.">
          <Select id="account" name="account" defaultValue={String(accounts[0]?.slot ?? 0)}>
            {accounts.map((a) => (
              <option key={a.slot} value={String(a.slot)}>
                {a.email}
              </option>
            ))}
          </Select>
        </Field>
      ) : null}
      <Field id="name" label="Company name" hint="The name your customers know you by.">
        <Input id="name" name="name" required maxLength={200} className="h-12 text-[15px]" autoComplete="organization" />
      </Field>
      <Field id="brand_name" label="First brand" hint="Often the same as the company. You can add more brands later.">
        <Input id="brand_name" name="brand_name" required maxLength={200} className="h-12 text-[15px]" />
      </Field>
      <p className="text-[13px] text-fg-muted">Starts in Indian rupees and India time. You can change both in Settings.</p>
      <Button type="submit" size="lg" className="mt-1 w-full" disabled={pending}>
        {pending ? "Creating…" : "Create organization"}
      </Button>
    </form>
  );
}
