/**
 * Activity history in plain words: an audit event's action code ("data_export.requested")
 * as a person reads it ("Data export requested"). The code stays on the row as its title.
 */
const WORDS: Record<string, string> = {
  org: "organization",
  kpi: "KPI",
  mfa: "second factor",
  ai: "AI",
  qa: "quality check",
  seo: "search",
  url: "link",
  id: "",
};

export function auditActionLabel(action: string): string {
  const words = action
    .split(/[._]/)
    .map((w) => WORDS[w] ?? w)
    .filter(Boolean)
    .join(" ");
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : action;
}
