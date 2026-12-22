"use client";

import { Field, Input, Select } from "@mos/ui";
import { useState } from "react";

const TARGET: Record<string, { label: string; placeholder: string; hint?: string }> = {
  page: { label: "Page address", placeholder: "https://…" },
  instagram: { label: "Instagram username", placeholder: "@username" },
  ad_link: {
    label: "Ad library link",
    placeholder: "https://www.facebook.com/ads/library/?id=…",
    hint: "Open the ad in Meta's Ad Library or Google's Ads Transparency Center and paste its link.",
  },
};

/**
 * "What to watch" and the box for it: the box's label, example and hint follow the choice,
 * so a page asks for an address and Instagram for a username.
 */
export function WatchTarget({ domains }: { domains: Record<string, string[]> }) {
  const [kind, setKind] = useState("page");
  const words = TARGET[kind] ?? TARGET.page!;
  const sites = [...new Set(Object.values(domains).flat())];
  const hint = kind === "page" && sites.length ? `A page on ${sites.slice(0, 3).join(", ")}.` : words.hint;
  return (
    <>
      <Field id="kind" label="What to watch">
        <Select id="kind" name="kind" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="page">A page on their website (prices, offers)</option>
          <option value="instagram">Their Instagram account</option>
          <option value="ad_link">An ad I found in an ad library</option>
        </Select>
      </Field>
      <Field id="target" label={words.label} hint={hint}>
        <Input id="target" name="target" placeholder={words.placeholder} required />
      </Field>
    </>
  );
}
