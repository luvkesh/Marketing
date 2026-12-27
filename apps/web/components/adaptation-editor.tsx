"use client";

import { Badge, Field, Input, Select, Textarea, type Tone } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";
import { useState } from "react";

import { ActionForm } from "@/components/action-form";
import {
  LIST_FIELDS,
  MODE_HINT,
  MODES,
  fieldLabel,
  mediaRule,
  oneLine,
  tagUsage,
  usage,
  type Limits,
} from "@/lib/adaptation";
import type { FormState } from "@/lib/form";

export interface AssetChoice {
  versionId: string;
  title: string;
  src: string;
  type: string | null;
  size: string | null;
  licence: { tone: Tone; label: string };
  /** Why it cannot be ticked (no right to use it is recorded…); null when it can. */
  blocked?: string | null;
}

function Counter({ label, over, under, problem }: { label: string; over: boolean; under?: string; problem?: string }) {
  const wrong = over || Boolean(under);
  return (
    <span className={wrong ? "font-medium text-danger" : "text-fg-muted"} data-over={over || undefined}>
      {label}
      {over ? ` (${problem ?? "over the limit"})` : under ? ` (${under})` : ""}
    </span>
  );
}

/**
 * Copy and media for one channel format, with live counts against the format's limits.
 * The API checks the same limits on save (nothing is cut) and again in QA.
 */
export function AdaptationEditor({
  action,
  limits,
  fields,
  initial,
  mode,
  assets,
  selected,
  library,
}: {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  /** The Media library, where pictures are added and their right to use is recorded. */
  library?: string;
  limits: Limits;
  fields: string[];
  initial: Record<string, string>;
  mode: string;
  assets: AssetChoice[];
  selected: string[];
}) {
  const [copy, setCopy] = useState<Record<string, string>>(initial);
  const [chosen, setChosen] = useState<string[]>(selected);
  const [how, setHow] = useState(mode);
  const tags = tagUsage(limits, copy);
  const types = limits.images?.types ?? [];
  const max = limits.max_media;
  // Never more than the format takes: a format of one picture swaps the picture, and a full
  // set takes no more ticks (the API would refuse the save).
  const toggle = (id: string) =>
    setChosen((now) =>
      now.includes(id) ? now.filter((v) => v !== id) : max === 1 ? [id] : max != null && now.length >= max ? now : [...now, id],
    );
  const count = chosen.length;
  const full = max != null && max > 1 && count >= max;
  const min = limits.min_media ?? 0;
  const mediaOver = max != null && count > max;
  // Too few is not "over the limit": say how many more are needed.
  const mediaUnder = count < min ? `pick at least ${min}` : undefined;
  return (
    <ActionForm action={action} submitLabel="Save channel version">
      <Field id="mode" label="How close it stays to the main version" hint={MODE_HINT[how]}>
        <Select id="mode" name="mode" value={how} onChange={(e) => setHow(e.target.value)}>
          {MODES.map((m) => (
            <option key={m.value} value={m.value}>
              {m.label}
            </option>
          ))}
        </Select>
      </Field>
      {fields.map((field) => {
        const value = copy[field] ?? "";
        const use = usage(limits, field, value);
        const list = LIST_FIELDS.has(field);
        const invalid = use.over || use.forbidden.length > 0 || undefined;
        return (
          <div key={field} className="flex flex-col gap-1">
            <Field id={`copy-${field}`} label={fieldLabel(field)} hint={list ? "One per line." : undefined}>
              {oneLine(limits, field) ? (
                <Input
                  id={`copy-${field}`}
                  name={`copy.${field}`}
                  value={value}
                  aria-invalid={invalid}
                  onChange={(e) => setCopy((now) => ({ ...now, [field]: e.target.value }))}
                />
              ) : (
                <Textarea
                  id={`copy-${field}`}
                  name={`copy.${field}`}
                  rows={field === "text" || field === "posts" ? 8 : list ? 3 : 2}
                  value={value}
                  aria-invalid={invalid}
                  onChange={(e) => setCopy((now) => ({ ...now, [field]: e.target.value }))}
                />
              )}
            </Field>
            <p className="text-[0.75rem]" data-testid={`count-${field}`}>
              {use.label ? (
                <Counter label={use.label} over={use.over} problem={use.problem} />
              ) : (
                <span className="text-fg-muted">No set length</span>
              )}
              {use.forbidden.length ? (
                <span className="block font-medium text-danger">Not allowed here: {use.forbidden.join(" ")}</span>
              ) : null}
            </p>
          </div>
        );
      })}
      {tags.length ? (
        <p className="flex gap-3 text-[0.75rem]" data-testid="count-tags">
          {tags.map((t) => (
            <Counter key={t.label} label={t.label} over={t.over} />
          ))}
        </p>
      ) : null}
      {/* A format that takes no pictures (an email newsletter here) has no picture picker; the
          page then reads none, so "the brand has no pictures yet" would not be true. */}
      {!limits.images && count === 0 ? null : (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-[0.8125rem] font-medium">Pictures</legend>
          <p className="text-[0.75rem]" data-testid="count-media">
            <Counter label={`This post takes ${mediaRule(limits).replace(/^(\w)/, (c) => c.toLowerCase())} ${count} chosen.`} over={mediaOver} under={mediaUnder} />
          </p>
          {full ? (
            <p className="text-[0.75rem] text-fg-muted" data-testid="media-full">
              That is as many as this kind of post takes. Untick one to choose another.
            </p>
          ) : null}
          {chosen.map((id) => (
            <input key={id} type="hidden" name="asset_version_ids" value={id} />
          ))}
          {assets.length === 0 ? (
            <p className="text-[0.8125rem] text-fg-muted">
              The brand has no pictures yet. Add them in the{" "}
              {library ? (
                <Link className="text-accent hover:underline" href={library}>
                  Media library
                </Link>
              ) : (
                "Media library"
              )}
              .
            </p>
          ) : (
            <ul className="grid grid-cols-2 gap-3 md:grid-cols-3">
              {assets.map((a) => {
                const position = chosen.indexOf(a.versionId);
                const wrongType = types.length > 0 && a.type !== null && !types.includes(a.type);
                const shut = wrongType || full || Boolean(a.blocked);
                return (
                  <li key={a.versionId}>
                    <label
                      className={`flex flex-col gap-1 rounded-md border p-2 text-[0.75rem] ${shut && position < 0 ? "cursor-not-allowed opacity-60" : "cursor-pointer"} ${position >= 0 ? "border-accent" : "border-border"}`}
                    >
                      <span className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={position >= 0}
                          // A type the format does not take, or a file without a right to use,
                          // cannot be ticked (it can still be unticked when an earlier version
                          // used it).
                          disabled={shut && position < 0}
                          onChange={() => toggle(a.versionId)}
                          aria-label={`Use ${a.title}`}
                          className="shrink-0"
                        />
                        <span className="line-clamp-2 min-w-0 font-medium wrap-anywhere">{a.title}</span>
                        {position >= 0 ? <span className="ml-auto text-fg-muted">#{position + 1}</span> : null}
                      </span>
                      <span className="relative block aspect-square w-full overflow-hidden rounded bg-surface-muted">
                        <Image src={a.src} alt="" fill unoptimized sizes="200px" className="object-contain" />
                      </span>
                      <span className="flex flex-wrap items-center gap-1">
                        <Badge tone={a.licence.tone}>{a.licence.label}</Badge>
                        {a.size ? <span className="text-fg-muted">{a.size}</span> : null}
                      </span>
                      {a.blocked ? <span className="text-fg-muted">{a.blocked}</span> : null}
                      {wrongType ? (
                        <span className="text-danger">
                          {a.type?.replace("image/", "").toUpperCase()} is not accepted here
                        </span>
                      ) : null}
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
        </fieldset>
      )}
    </ActionForm>
  );
}
