/**
 * What each built-in role may do, mirroring the API's matrix (`mos.iam.permissions`), so a
 * page offers only the controls the person can use. The API still decides every request:
 * this only hides buttons that would end in "Your role does not allow this".
 * A custom role's permissions are not on the page, so it sees every control.
 */
const READ = ["org.read", "members.read", "brand.read", "company.read", "knowledge.read", "analytics.read"];
const WRITE_CONTENT = [
  "company.write",
  "guidelines.write",
  "catalog.write",
  "audience.write",
  "objectives.write",
  "knowledge.write",
  "planning.write",
  "creative.write",
];
const OWNER_ONLY = ["org.delete", "org.export", "budget.manage", "brand.site_read", "ingestion_keys.manage", "payments.manage"];
const EVERYTHING = [
  ...READ,
  ...WRITE_CONTENT,
  ...OWNER_ONLY,
  "org.update",
  "members.manage",
  "brand.manage",
  "claims.approve",
  "strategy.approve",
  "content.approve",
  "facts.confirm",
  "audit.read",
  "governance.manage",
  "autonomy.manage",
  "approvals.decide",
  "data.manage",
  "reports.write",
  "actions.execute",
  "ads.manage",
  "integrations.manage",
  "contacts.read",
  "contacts.manage",
  "contacts.export",
];

export const ROLE_PERMISSIONS: Record<string, ReadonlySet<string>> = {
  owner: new Set(EVERYTHING),
  admin: new Set(EVERYTHING.filter((p) => !OWNER_ONLY.includes(p))),
  marketer: new Set([...READ, ...WRITE_CONTENT, "actions.execute", "ads.manage", "contacts.read", "contacts.manage", "reports.write"]),
  approver: new Set([
    ...READ,
    "approvals.decide",
    "claims.approve",
    "strategy.approve",
    "content.approve",
    "facts.confirm",
    "audit.read",
  ]),
  analyst: new Set([...READ, "audit.read", "data.manage", "reports.write"]),
  viewer: new Set(READ),
};

/** Whether a member with this role may use a control that needs `permission`. */
export function can(role: string, permission: string): boolean {
  if (role === "custom") return true;
  return ROLE_PERMISSIONS[role]?.has(permission) ?? false;
}

/** The person's role in an organization, from `GET /me` ("viewer" when not found). */
export function roleIn(me: { memberships: { organization_id: string; role: string }[] }, org: string): string {
  return me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
}
