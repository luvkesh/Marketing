/**
 * Pauses (SECURITY_AND_GOVERNANCE.md §2, backlog 2.4.2): what a pause covers, and the
 * status shown on every page, in plain words.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { channelName } from "./inbox";
import { departmentName } from "./names";
import { DEFAULT_LOCALE, type Locale, translator } from "@/lib/i18n";
import type { MessageKey } from "@/lib/i18n/en";

export type Pause = components["schemas"]["PauseOut"];
export type Pauses = components["schemas"]["PausesOut"];
export type PauseScope = components["schemas"]["PauseIn"]["scope_type"];

/**
 * Channel keys as the field takes them: the API's lower-case keys, but a capital (phones
 * write "Instagram") or a stray space is let through and fixed by `channelKey`.
 */
export const CHANNEL_PATTERN = "\\s*[A-Za-z][A-Za-z0-9_]*\\s*";

/** A typed channel as the API's key: "Instagram " is "instagram". */
export const channelKey = (typed: string): string => typed.trim().toLowerCase();

type Names = (id: string) => string | undefined;

function where(brandId: string | null, brandName: Names): string {
  return brandId ? `in ${brandName(brandId) ?? "another brand"}` : "in every brand";
}

/** "Social posts department in every brand", "Brand Main", "Whole organization". */
export function scopeLabel(pause: Pick<Pause, "scope_type" | "brand_id" | "scope_key">, brandName: Names): string {
  const key = pause.scope_key ?? "";
  switch (pause.scope_type) {
    case "org":
      return "Whole organization";
    case "brand":
      return `Brand ${pause.brand_id ? (brandName(pause.brand_id) ?? "another brand") : ""}`.trim();
    case "department":
      return `${departmentName(key)} department ${where(pause.brand_id, brandName)}`;
    case "channel":
      return `${channelName(key)} channel ${where(pause.brand_id, brandName)}`;
    case "campaign":
      return `Campaign ${key} ${where(pause.brand_id, brandName)}`;
    default:
      return pause.scope_type;
  }
}

/**
 * The badge beside a pause on the Pause page: what it stops, seen from this brand. Only a
 * whole-organization or brand pause stops everything here; the finer ones stop a part.
 */
export function pauseBadge(pause: Pick<Pause, "scope_type" | "brand_id">, brandId: string): { tone: Tone; label: string } {
  if (pause.brand_id !== null && pause.brand_id !== brandId) return { tone: "neutral", label: "Other brand" };
  if (pause.scope_type === "org") return { tone: "danger", label: "Stops the whole organization" };
  if (pause.scope_type === "brand") return { tone: "danger", label: "Stops this brand" };
  return { tone: "warning", label: "Stops part of this brand" };
}

/** The pauses that stop work in this brand: everything not limited to another brand. */
/**
 * Whether someone may lift a pause: people on every brand lift any (``myBrands`` null);
 * someone limited to some brands lifts only those brands' own pauses, never one on every
 * brand (the API refuses with `all_brands_required`).
 */
export function mayLift(pause: Pick<Pause, "brand_id">, myBrands: readonly string[] | null): boolean {
  if (myBrands === null) return true;
  return pause.brand_id !== null && pause.brand_id !== undefined && myBrands.includes(pause.brand_id);
}

export function forBrand(pauses: readonly Pause[], brandId: string): Pause[] {
  return pauses.filter((p) => p.brand_id === null || p.brand_id === brandId);
}

/**
 * The status on every page: whether the AI can act in this brand, in words. English by
 * default, for a sentence of an English page ("Paused: this brand. Your AI helpers…"); a
 * status shown on its own, beside the top bar's, takes the person's language.
 */
export function pauseStatus(
  view: Pauses | null,
  brandId: string,
  locale: Locale = DEFAULT_LOCALE,
): { tone: Tone; label: string } {
  const { tone, key, n } = pauseState(view, brandId);
  return { tone, label: translator(locale)(key, { n }) };
}

/** The same status as a message key, for the top bar in the person's language. */
export function pauseState(view: Pauses | null, brandId: string): { tone: Tone; key: PauseKey; n: number } {
  // The pauses could not be read: say so, never "AI is on" (missing is not zero).
  if (!view) return { tone: "warning", key: "pause.unknown", n: 0 };
  const covering = forBrand(view.pauses, brandId);
  const n = covering.length;
  if (view.global_pause) return { tone: "danger", key: "pause.platform", n };
  if (covering.some((p) => p.scope_type === "org")) return { tone: "danger", key: "pause.org", n };
  if (covering.some((p) => p.scope_type === "brand")) return { tone: "danger", key: "pause.brand", n };
  if (n > 0) return { tone: "warning", key: n === 1 ? "pause.partly.one" : "pause.partly.many", n };
  return { tone: "neutral", key: "pause.on", n };
}

type PauseKey = Extract<MessageKey, `pause.${string}`>;

/** The confirmation after pausing or releasing; anything else shows nothing. */
export function pauseMessage(value: string | string[] | undefined): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  if (v === "paused") return "Paused. Nothing new starts there from now on.";
  if (v === "already") return "That was already paused.";
  if (v === "released") return "Pause lifted. The AI can act there again, within its permissions.";
  return null;
}
