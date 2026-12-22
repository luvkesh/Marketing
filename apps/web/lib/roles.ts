/**
 * What a member may do, so a page offers only the controls the person can use. The API
 * still decides every request: this only hides buttons that would end in "Your role does
 * not allow this". `GET /me` gives each membership its effective permissions (the built-in
 * matrix, or the organization's own role); `ROLE_PERMISSIONS` mirrors the API's built-in
 * matrix (`mos.iam.permissions`) for the Roles and rights page and as a fallback.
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

/** A member's rights in one organization: the permissions they hold there. */
export type Rights = ReadonlySet<string>;

type Membership = { organization_id: string; role: string; permissions?: readonly string[] };

/**
 * The person's rights in an organization, from `GET /me`: the permissions the API reports
 * for the membership (an own role's included), else the built-in role's. None when not a
 * member, and none for an own ("custom") role the API did not describe.
 */
export function rightsIn(me: { memberships: readonly Membership[] }, org: string): Rights {
  const m = me.memberships.find((x) => x.organization_id === org);
  if (!m) return new Set();
  if (m.permissions && m.permissions.length) return new Set(m.permissions);
  return ROLE_PERMISSIONS[m.role] ?? new Set();
}

/** Whether a member with these rights may use a control that needs `permission`. */
export function can(rights: Rights, permission: string): boolean {
  return rights.has(permission);
}

/** The person's role in an organization, from `GET /me` ("viewer" when not found). */
export function roleIn(me: { memberships: readonly { organization_id: string; role: string }[] }, org: string): string {
  return me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
}
