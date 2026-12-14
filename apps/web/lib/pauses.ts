/**
 * Pause switches (SECURITY_AND_GOVERNANCE.md §2, backlog 2.4.2): what a pause covers, and the
 * status shown on every page.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { words } from "./autonomy";

export type Pause = components["schemas"]["PauseOut"];
export type Pauses = components["schemas"]["PausesOut"];
export type PauseScope = components["schemas"]["PauseIn"]["scope_type"];

/** Roles with `governance.manage` (mos.iam.permissions); the API checks it again. */
export const PAUSING_ROLES: readonly string[] = ["owner", "admin"];

/** Channel keys as the API accepts them. */
export const CHANNEL_PATTERN = "[a-z][a-z0-9_]*";

type Names = (id: string) => string | undefined;

function where(brandId: string | null, brandName: Names): string {
  return brandId ? `in ${brandName(brandId) ?? "another brand"}` : "in every brand";
}

/** "Organic social department in every brand", "Brand Main", "Whole organization". */
export function scopeLabel(pause: Pick<Pause, "scope_type" | "brand_id" | "scope_key">, brandName: Names): string {
  const key = pause.scope_key ?? "";
  switch (pause.scope_type) {
    case "org":
      return "Whole organization";
    case "brand":
      return `Brand ${pause.brand_id ? (brandName(pause.brand_id) ?? "another brand") : ""}`.trim();
    case "department":
      return `${words(key)} department ${where(pause.brand_id, brandName)}`;
    case "channel":
      return `${key} channel ${where(pause.brand_id, brandName)}`;
    case "campaign":
      return `Campaign ${key} ${where(pause.brand_id, brandName)}`;
    default:
      return pause.scope_type;
  }
}

/** The pauses that stop work in this brand: everything not limited to another brand. */
export function forBrand(pauses: readonly Pause[], brandId: string): Pause[] {
  return pauses.filter((p) => p.brand_id === null || p.brand_id === brandId);
}

/** The status on every page: whether agents can act in this brand. */
export function pauseStatus(view: Pauses, brandId: string): { tone: Tone; label: string } {
  if (view.global_pause) return { tone: "danger", label: "Paused: whole platform" };
  const covering = forBrand(view.pauses, brandId);
  if (covering.some((p) => p.scope_type === "org")) return { tone: "danger", label: "Paused: whole organization" };
  if (covering.some((p) => p.scope_type === "brand")) return { tone: "danger", label: "Paused: this brand" };
  if (covering.length > 0) {
    const n = covering.length;
    return { tone: "warning", label: `Partly paused: ${n} switch${n === 1 ? "" : "es"}` };
  }
  return { tone: "neutral", label: "Agents can act" };
}

/** The confirmation after pausing or releasing; anything else shows nothing. */
export function pauseMessage(value: string | string[] | undefined): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  if (v === "paused") return "Paused. New actions in that scope are refused from now on.";
  if (v === "already") return "That was already paused.";
  if (v === "released") return "Released. Agents can act in that scope again, within their autonomy levels.";
  return null;
}
