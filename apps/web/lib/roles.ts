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

/** How a "who can" sentence names each built-in role (the owner role is called Super Admin). */
const ROLE_PLURAL: Record<string, string> = {
  owner: "your Super Admin",
  admin: "admins",
  marketer: "marketers",
  approver: "approvers",
  analyst: "analysts",
  viewer: "viewers",
};

/** A role the business made (`GET /orgs/{org}/roles` → `custom`). */
export type OwnRole = { name: string; permissions: readonly string[]; status?: string };

/**
 * Who reads the sentence and which roles the business made. `reader` is the reader's role
 * name (`roleIn`): the Super Admin is never told about "your Super Admin" as someone else.
 */
export type WhoCanContext = { roles?: readonly OwnRole[] | null; reader?: string };

/** "A", "A and B", "A, B and C". */
function listed(items: readonly string[], last = "and"): string {
  return items.length === 1 ? items[0]! : `${items.slice(0, -1).join(", ")} ${last} ${items.at(-1)!}`;
}

/**
 * "approvals.decide" → "Your Super Admin, admins and approvers": the built-in roles that
 * hold a permission, from the matrix above so the sentence cannot drift from the rights, and
 * the business's own active roles that hold it ("people with the “Writer” role"). To the
 * Super Admin the first part reads "You"; to an admin (any built-in role that holds it) it
 * reads "You, your Super Admin, other admins …".
 */
export function whoCan(permission: string, context: WhoCanContext = {}): string {
  const holders = Object.entries(ROLE_PERMISSIONS)
    .filter(([, rights]) => rights.has(permission))
    .map(([role]) => role);
  // A reader whose own built-in role holds it is named first, and the rest of their role
  // are "other admins": an admin is never told that "admins" do what they do themself.
  const reader = context.reader && context.reader !== "owner" && holders.includes(context.reader) ? context.reader : null;
  const roles = holders.map((role) =>
    role === "owner" && context.reader === "owner"
      ? "you"
      : role === reader
        ? `other ${ROLE_PLURAL[role] ?? role}`
        : (ROLE_PLURAL[role] ?? role),
  );
  if (reader) roles.unshift("you");
  const own = (context.roles ?? [])
    .filter((r) => (r.status ?? "active") === "active" && r.permissions.includes(permission))
    .map((r) => `“${r.name}”`);
  if (own.length) roles.push(`people with the ${listed(own, "or")} role`);
  if (roles.length === 0) return "People whose role allows it";
  const text = listed(roles);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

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

/**
 * The brands the person works on in an organization, from `GET /me`: null for every brand
 * (and when not described), else their brand ids.
 */
export function myBrands(
  me: { memberships: readonly { organization_id: string; brand_ids?: readonly string[] | null }[] },
  org: string,
): readonly string[] | null {
  return me.memberships.find((m) => m.organization_id === org)?.brand_ids ?? null;
}

/**
 * Whether the person may change what belongs to the whole organization with `permission`
 * (a new brand, its currency and country, its plan, every-brand pauses and AI permissions):
 * the right, and access to every brand. The API refuses everyone limited to some brands
 * (`all_brands_required`), so the page offers these controls to nobody else.
 */
export function canOrgWide(
  me: { memberships: readonly (Membership & { brand_ids?: readonly string[] | null })[] },
  org: string,
  permission: string,
): boolean {
  return can(rightsIn(me, org), permission) && myBrands(me, org) === null;
}
