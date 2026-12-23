import { kpiName } from "./kpi-names";

/**
 * The numbers a goal or a post can track, grouped the way an owner thinks about them
 * ("Sales and money", "Website visits") instead of one list of about eighty. The groups
 * are the registry's categories (mos.measurement), in the order people reach for them.
 */
const GROUPS: readonly (readonly [string, string])[] = [
  ["revenue", "Sales and money"],
  ["leads", "Leads"],
  ["traffic", "Website visits"],
  ["search", "Search"],
  ["reach", "Reach"],
  ["engagement", "Engagement"],
  ["efficiency", "Costs and efficiency"],
  ["retention", "Keeping customers"],
  ["reputation", "Reviews and reputation"],
  ["operations", "How the work runs"],
  ["site_health", "Website speed"],
];

export interface KpiGroup<T> {
  label: string;
  items: T[];
}

/**
 * Groups in a fixed order, names A to Z inside each; a category not known here comes last.
 * A number with a registry key is named by its plain name (`kpiName`), so a goal, a post and
 * a scheduled report call the same number the same thing.
 */
export function groupKpis<T extends { key?: string; name: string; category: string }>(kpis: readonly T[]): KpiGroup<T>[] {
  const named = kpis.map((k) => (k.key ? { ...k, name: kpiName(k.key, k.name) } : k));
  const byName = (a: T, b: T) => a.name.localeCompare(b.name, "en");
  const known = new Set(GROUPS.map(([key]) => key));
  const groups = GROUPS.map(([key, label]) => ({ label, items: named.filter((k) => k.category === key).sort(byName) }));
  const other = named.filter((k) => !known.has(k.category)).sort(byName);
  return [...groups, { label: "Other", items: other }].filter((g) => g.items.length > 0);
}
