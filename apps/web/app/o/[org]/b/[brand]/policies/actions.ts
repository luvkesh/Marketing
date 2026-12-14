"use server";

import type { ApiClient } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { changeNote, edited, type Mode, parseRule, type RuleIn } from "@/lib/policies";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/policies`;
const GONE = "That rule is not in the current version any more. Refresh the page.";

type Change = Parameters<typeof edited>[1];

/**
 * Every change sends the whole rule set, built from the current version, together with the
 * version the person was looking at: if someone saved another version since, the API
 * refuses (`concurrent_change`) rather than drop their change. A new version needs MFA
 * step-up; the API asks for it and ActionForm sends the person to confirm.
 */
async function apply(
  org: string,
  brand: string,
  seen: number,
  change: Change,
  note: (rules: readonly RuleIn[]) => string,
): Promise<FormState> {
  if (!Number.isInteger(seen) || seen < 0) return { error: "This page is out of date. Refresh it." };
  const client: ApiClient = await api(path(org, brand));
  const orgPath = { params: { path: { org_id: org } } };
  const now = await client.GET("/api/v1/orgs/{org_id}/governance/policies", orgPath);
  if (now.error) return problemState(now.error);
  const rules = now.data.current?.rules ?? [];
  if ("add" in change && rules.some((r) => r.id === change.add.id)) {
    return { error: "Someone changed the rules since the page loaded. Refresh the page and try again." };
  }
  const next = edited(rules, change);
  if (next === null) return { error: GONE };
  const result = await client.PUT("/api/v1/orgs/{org_id}/governance/policies", {
    ...orgPath,
    body: { rules: next, expected_version: seen, note: note(rules) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}?saved=${result.data.version}&changed=${result.response.status === 201 ? 1 : 0}`);
}

/** Saves the rule shown on the review card, as a new rule or in place of the one changed. */
export async function saveRule(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const rule = parseRule(text(form, "rule"));
  if (!rule) return { error: "This review is out of date. Review the rule again." };
  const replacing = optional(form, "replacing");
  return apply(
    org,
    brand,
    Number(text(form, "version")),
    replacing ? { replace: replacing, rule } : { add: rule },
    () => changeNote(replacing ? "changed" : "added", rule),
  );
}

export async function removeRule(org: string, brand: string, id: string, seen: number): Promise<FormState> {
  return apply(org, brand, seen, { remove: id }, (rules) =>
    changeNote("removed", rules.find((r) => r.id === id) ?? { description: id }),
  );
}

export async function setRuleMode(org: string, brand: string, id: string, seen: number, mode: Mode): Promise<FormState> {
  return apply(org, brand, seen, { id, mode }, (rules) => changeNote(mode, rules.find((r) => r.id === id) ?? { description: id }));
}

/**
 * Makes an earlier version's rules current again, as a new version, from the current version
 * the person was looking at (`seen`). Needs MFA step-up like any new version.
 */
export async function restoreVersion(org: string, brand: string, version: number, seen: number): Promise<FormState> {
  if (!Number.isInteger(seen) || seen < 0 || !Number.isInteger(version) || version < 1) {
    return { error: "This page is out of date. Refresh it." };
  }
  const client: ApiClient = await api(`${path(org, brand)}/versions/${version}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/governance/policies/{version}/restore", {
    params: { path: { org_id: org, version } },
    body: { expected_version: seen },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}?saved=${result.data.version}&changed=${result.response.status === 201 ? 1 : 0}`);
}
