"use client";

import { Field, Input, PictureChoice, Select } from "@mos/ui";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { AD_PLATFORMS, type AdPlatform, adPlatformForm } from "@/lib/onboarding";

/**
 * The setup step's "Add ad account" fields. Picking Facebook and Instagram or Google swaps
 * every label, example and hint to that platform's own words, so Meta's form never talks
 * about Google and Google's never talks about Meta.
 */
export function AdAccountFields({
  icons,
  currencies,
  currency,
}: {
  /** Each platform's logo, drawn by the server page. */
  icons: Record<AdPlatform, ReactNode>;
  currencies: readonly string[];
  currency: string;
}) {
  const [platform, setPlatform] = useState<AdPlatform>("meta_ads");
  const ref = useRef<HTMLDivElement>(null);
  const form = adPlatformForm(platform);

  // "Add ad account" clears the form after a save, which puts the tiles back on Meta.
  useEffect(() => {
    const owner = ref.current?.closest("form");
    if (!owner) return;
    const reset = () => setPlatform("meta_ads");
    owner.addEventListener("reset", reset);
    return () => owner.removeEventListener("reset", reset);
  }, []);

  return (
    <div
      ref={ref}
      className="flex flex-col gap-4"
      onChange={(e) => {
        const target = e.target as HTMLInputElement;
        if (target.name === "platform" && (target.value === "meta_ads" || target.value === "google_ads")) setPlatform(target.value);
      }}
    >
      <PictureChoice
        name="platform"
        legend="Where you advertise"
        defaultValue="meta_ads"
        options={AD_PLATFORMS.map((p) => ({ value: p.key, label: p.tile, hint: p.tileHint, glow: p.glow, icon: icons[p.key] }))}
      />
      {/* key: a Meta ID typed in never carries over to the Google form, or the other way round. */}
      <div key={platform} className="grid gap-4 md:grid-cols-2" data-platform={platform}>
        <Field id="ad_account_ref" label={form.account.label} hint={form.account.hint}>
          <Input id="ad_account_ref" name="account_ref" required maxLength={40} placeholder={form.account.placeholder} />
        </Field>
        <Field id="ad_manager_ref" label={form.manager.label} hint={form.manager.hint}>
          <Input id="ad_manager_ref" name="manager_ref" maxLength={40} placeholder={form.manager.placeholder} />
        </Field>
        <Field id="ad_display_name" label="Name (optional)" hint={form.nameHint}>
          <Input id="ad_display_name" name="display_name" maxLength={200} />
        </Field>
        <Field id="ad_currency" label="Currency the account pays in" hint={form.currencyHint}>
          <Select id="ad_currency" name="currency" defaultValue={currency}>
            {currencies.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
        </Field>
      </div>
      <p className="text-[13px] text-fg-muted">
        {form.connects}
      </p>
    </div>
  );
}
