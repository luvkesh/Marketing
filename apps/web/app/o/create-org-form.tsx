"use client";

import { Button, Field, InlineAlert, Input, Select } from "@mos/ui";
import { useRef, useState, useSyncExternalStore } from "react";

import { countryChoices, countryName, currencyOf, DEFAULT_COUNTRY, guessCountry, zoneFor } from "@/lib/countries";
import { currencyName } from "@/lib/preferences";
import { RESUMED_AFTER_UPDATE, useResilientAction } from "@/lib/use-resilient-action";

import { createOrganization, type FormState } from "./actions";

const noChanges = () => () => {};

/** "Europe/London GB": this browser's time zone and the country it suggests. */
function browserGuess(): string {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return `${zone} ${guessCountry(zone, navigator.languages)}`;
}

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
  const formRef = useRef<HTMLFormElement>(null);
  // A page left open across an app update reloads into the new one and keeps the names typed.
  const { state, formProps, pending, resumed } = useResilientAction<FormState>(createOrganization, {}, formRef);
  // Where the business is: guessed from this browser's time zone and language (the server
  // cannot know them, so the page first shows India), until the person picks a country.
  const browser = useSyncExternalStore(noChanges, browserGuess, () => "");
  const [browserZone = "", guessed = DEFAULT_COUNTRY] = browser ? browser.split(" ") : [];
  const [picked, setPicked] = useState<string | null>(null);
  const country = picked ?? guessed;
  const currency = currencyOf(country);
  const zone = zoneFor(country, browserZone);
  const countries = countryChoices(country)
    .map((c) => ({ code: c, name: countryName(c, "en-IN") }))
    .sort((a, b) => a.name.localeCompare(b.name, "en-IN"));
  return (
    // Submitted through a transition, not by `<form action>`: React resets a form after an
    // action, so a refused name used to clear what the person typed. The `action` is for a
    // press made before the page is ready (see ActionForm).
    <form
      ref={formRef}
      {...formProps}
      className="flex flex-col gap-4"
    >
      {resumed ? <InlineAlert tone="info" title={RESUMED_AFTER_UPDATE} /> : null}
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
        <Input id="name" name="name" required maxLength={200} className="h-12 text-[0.9375rem]" autoComplete="organization" />
      </Field>
      <Field id="brand_name" label="First brand" hint="Often the same as the company. You can add more brands later.">
        <Input id="brand_name" name="brand_name" required maxLength={200} className="h-12 text-[0.9375rem]" />
      </Field>
      <Field
        id="country"
        label="Where is your business?"
        hint={`Money starts in ${currency ? currencyName(currency, "en-IN") : "your currency"} and times in ${zone.replaceAll("_", " ")}. You can change them later in Settings.`}
      >
        <Select
          id="country"
          name="country"
          value={country}
          onChange={(event) => setPicked(event.target.value)}
          className="h-12 text-[0.9375rem]"
        >
          {countries.map((c) => (
            <option key={c.code} value={c.code}>
              {c.name}
            </option>
          ))}
        </Select>
      </Field>
      <input type="hidden" name="browser_zone" value={browserZone} />
      <Button type="submit" size="lg" className="mt-1 w-full" disabled={pending}>
        {pending ? "Creating…" : "Create business"}
      </Button>
    </form>
  );
}
