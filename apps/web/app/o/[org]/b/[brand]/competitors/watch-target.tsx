"use client";

import { Field, Input, Select } from "@mos/ui";
import { useEffect, useRef, useState } from "react";

import { watchHint } from "@/lib/competitors";

const TARGET: Record<string, { label: string; placeholder: string; hint?: string }> = {
  page: { label: "Page address", placeholder: "https://…" },
  instagram: { label: "Instagram username", placeholder: "@username" },
  ad_link: {
    label: "Ad library link",
    placeholder: "https://www.facebook.com/ads/library/?id=…",
    hint: "Open the ad in Meta's Ad Library or Google's Ads Transparency Center and paste its link.",
  },
};

export interface WatchCompetitor {
  id: string;
  name: string;
  domains: string[];
}

/**
 * "Competitor", "What to watch" and the box for it: the box's label, example and hint follow
 * the choices, so a page asks for an address on the chosen competitor's own sites and
 * Instagram for a username.
 */
export function WatchTarget({ competitors }: { competitors: WatchCompetitor[] }) {
  const first = competitors[0]?.id ?? "";
  const [competitor, setCompetitor] = useState(first);
  const [kind, setKind] = useState("page");
  const ref = useRef<HTMLDivElement>(null);
  // The form resets after a watch is added: the choices go back with it.
  useEffect(() => {
    const form = ref.current?.closest("form");
    if (!form) return;
    const reset = () => {
      setCompetitor(first);
      setKind("page");
    };
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, [first]);
  const words = TARGET[kind] ?? TARGET.page!;
  const sites = competitors.find((c) => c.id === competitor)?.domains ?? [];
  const hint = kind === "page" ? (watchHint(sites) ?? words.hint) : words.hint;
  return (
    <div ref={ref} className="flex flex-col gap-3">
      <Field id="competitor_id" label="Competitor">
        <Select id="competitor_id" name="competitor_id" value={competitor} onChange={(e) => setCompetitor(e.target.value)}>
          {competitors.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
      </Field>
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
    </div>
  );
}
