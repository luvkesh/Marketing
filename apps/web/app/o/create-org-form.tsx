"use client";

import { Button, Field, InlineAlert, Input, Select } from "@mos/ui";
import { useActionState, useTransition } from "react";

import { fieldsOf } from "@/lib/form-fields";

import { createOrganization, type FormState } from "./actions";

/**
 * With several accounts signed in, `accounts` lists them so the person picks the owner.
 * `defaultSlot` is the one picked to start with: the page passes an account that has no
 * business yet (usually the one just added), so a new business does not land on the first.
 */
export function CreateOrganizationForm({
  accounts = [],
  defaultSlot,
}: {
  accounts?: { slot: number; email: string }[];
  defaultSlot?: number | undefined;
}) {
  const initialSlot = accounts.some((a) => a.slot === defaultSlot) ? defaultSlot : accounts[0]?.slot;
  const [state, action, pending] = useActionState<FormState, FormData>(createOrganization, {});
  const [, startTransition] = useTransition();
  return (
    // Submitted through a transition, not by `<form action>`: React resets a form after an
    // action, so a refused name used to clear what the person typed. The `action` is for a
    // press made before the page is ready (see ActionForm).
    <form
      action={action}
      onSubmit={(event) => {
        event.preventDefault();
        const data = fieldsOf(event.currentTarget);
        startTransition(() => action(data));
      }}
      className="flex flex-col gap-4"
    >
      {state.error ? <InlineAlert tone="danger" title={state.error} /> : null}
      {accounts.length > 1 ? (
        <Field id="account" label="Owned by" hint="The signed-in account that becomes its Super Admin.">
          <Select id="account" name="account" defaultValue={String(initialSlot ?? 0)}>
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
        {pending ? "Creating…" : "Create business"}
      </Button>
    </form>
  );
}
