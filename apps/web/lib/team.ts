/**
 * Team: members and invitations (backlog 1.2.5). The API checks every rule again; these
 * helpers only decide what to show.
 */
import type { components } from "@mos/api-client";

import type { ArtName } from "@/lib/art";

export type Member = components["schemas"]["MemberOut"];
export type Invitation = components["schemas"]["InvitationOut"];
/** A built-in role. A member may instead hold one of the business's own roles ("custom"). */
export type Role = components["schemas"]["InvitationOut"]["role"];
export type RolesOut = components["schemas"]["RolesOut"];
export type CustomRole = components["schemas"]["CustomRoleOut"];

/** Roles that need a recent second factor to grant (MFA step-up). */
export const PRIVILEGED_ROLES: readonly string[] = ["owner", "admin", "approver"];

export const ROLES: readonly { value: Role; label: string; hint: string }[] = [
  // Shown as Super Admin (owner, 2026-12-20); the API keeps the name "owner".
  { value: "owner", label: "Super Admin", hint: "Every right, including budgets, payments and deleting the account." },
  { value: "admin", label: "Admin", hint: "Everything except budgets, payments and deleting the account." },
  { value: "marketer", label: "Marketer", hint: "Edits company and brand content, runs publishing and ads." },
  { value: "approver", label: "Approver", hint: "Decides approvals, approves statements and facts, reads the activity history." },
  { value: "analyst", label: "Analyst", hint: "Manages data sources and uploads, reads the activity history." },
  { value: "viewer", label: "Viewer", hint: "Reads everything, changes nothing." },
];

/** A member's role in words: a built-in role's name, or the business's own role's name. */
export function roleLabel(role: string, customName?: string | null): string {
  if (role === "custom") return customName ?? "Own role";
  return ROLES.find((r) => r.value === role)?.label ?? role;
}

/** The roles this person may give: only Super Admins make Super Admins. */
export function grantableRoles(myRole: string): typeof ROLES {
  return myRole === "owner" ? ROLES : ROLES.filter((r) => r.value !== "owner");
}

/** A member's role on Team: as `roleLabel`, with "(retired)" after one of the business's roles that was retired. */
export function memberRoleLabel(member: Pick<Member, "role" | "custom_role_id" | "custom_role_name">, roles: RolesOut): string {
  const label = roleLabel(member.role, member.custom_role_name);
  if (member.role !== "custom") return label;
  const found = roles.custom.find((r) => r.id === member.custom_role_id);
  return found && found.status === "active" ? label : `${label} (retired)`;
}

/** Whether a member's role can no longer be held: one of the business's roles, retired. */
export function roleRetired(member: Pick<Member, "role" | "custom_role_id">, roles: RolesOut): boolean {
  return member.role === "custom" && !roles.custom.some((r) => r.id === member.custom_role_id && r.status === "active");
}

/**
 * "All brands", or the named brands. Brands this person cannot see are counted, never named
 * ("Second and 1 other brand"), so a brand-limited member learns nothing and nothing reads as broken.
 */
export function brandSummary(brandIds: string[] | null, brandName: (id: string) => string | undefined): string {
  if (brandIds === null) return "All brands";
  const named = brandIds.map(brandName).filter((n): n is string => n !== undefined);
  const others = brandIds.length - named.length;
  if (others === 0) return named.length ? named.join(", ") : "No brands";
  const rest = `${others} ${named.length ? "other " : ""}brand${others === 1 ? "" : "s"}`;
  return named.length ? `${named.join(", ")} and ${rest}` : rest;
}

/**
 * The names of the roles whose rights include `right`: built-in ones, then the business's own
 * active ones ("Super Admin, Admin and Team helper"). Built from the roles list, so a business's
 * own role that holds the right is named too.
 */
export function rolesHolding(roles: RolesOut, right: string): string {
  const names = [
    ...ROLES.filter((r) => roles.built_in.find((b) => b.name === r.value)?.permissions.includes(right)).map((r) => r.label),
    ...roles.custom.filter((r) => r.status === "active" && r.permissions.includes(right)).map((r) => r.name),
  ];
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** The link the invited person opens. Its secret is only in this link. */
export function invitationLink(webUrl: string, org: string, invitation: string, token: string): string {
  const url = new URL(`/invitations/${encodeURIComponent(org)}/${encodeURIComponent(invitation)}`, webUrl);
  url.searchParams.set("token", token);
  return url.toString();
}

/** Why an invitation link cannot be used, in words. */
export function invitationProblem(code: string | undefined): string {
  switch (code) {
    case "invitation_accepted":
      return "This invitation has already been used.";
    case "invitation_revoked":
      return "This invitation was withdrawn or replaced by a newer one. Ask for a new link.";
    case "invitation_expired":
      return "This invitation has expired. Ask the person who invited you for a new link.";
    case "already_member":
      return "You are already a member of this organization.";
    case "organization_suspended":
      return "This business is suspended by the platform, so nobody can join it until it is resumed. Ask the person who invited you.";
    default:
      return "This invitation link is not valid. Check that you copied all of it.";
  }
}

export function teamMessage(done: string | string[] | undefined): string | null {
  switch (Array.isArray(done) ? done[0] : done) {
    case "withdrawn":
      return "Invitation withdrawn. Its link no longer works.";
    case "role":
      return "Role changed.";
    case "removed":
      return "Member removed. They can no longer open this organization.";
    case "restored":
      return "Member restored.";
    case "stepped-down":
      return "You stepped down to Admin. Another Super Admin can make you one again.";
    case "access":
      return "Rights and brands saved. They apply from their next click.";
    case "role-created":
      return "Role made. You can give it to people on the Team page.";
    case "role-saved":
      return "Role saved. Everyone who has it gets the change from their next click.";
    case "role-archived":
      return "Role retired. Nobody can be given it any more.";
    case "second-person-on":
      return "Saved. Someone other than the writer now approves content.";
    case "second-person-off":
      return "Saved. Approvers may now approve their own content, with a tick.";
    default:
      return null;
  }
}

/**
 * Every right (API permission) in plain words, grouped as the Roles page shows them. The
 * test checks this covers mos.iam.permissions.PERMISSIONS exactly.
 */
export type Right = { key: string; label: string; art: ArtName };
export type RightGroup = { title: string; art: ArtName; about: string; rights: readonly Right[] };

export const RIGHT_GROUPS: readonly RightGroup[] = [
  {
    title: "Account",
    art: "key",
    about: "Settings, data and the activity history.",
    rights: [
      { key: "org.read", label: "See the account", art: "house" },
      { key: "org.update", label: "Change account settings", art: "settings" },
      { key: "org.export", label: "Download all the account's data", art: "archive" },
      { key: "org.delete", label: "Delete the account", art: "flame" },
      { key: "audit.read", label: "See the activity history", art: "history" },
    ],
  },
  {
    title: "People",
    art: "users",
    about: "Who is on the team.",
    rights: [
      { key: "members.read", label: "See the team", art: "users" },
      { key: "members.manage", label: "Invite people and change their rights", art: "handshake" },
    ],
  },
  {
    title: "Brands and business details",
    art: "building",
    about: "What the AI knows about the business.",
    rights: [
      { key: "brand.read", label: "See brands", art: "building" },
      { key: "brand.manage", label: "Add and change brands", art: "sprout" },
      { key: "brand.site_read", label: "Confirm the brand's own website", art: "globe" },
      { key: "company.read", label: "See business details", art: "clipboard-list" },
      { key: "company.write", label: "Change business details", art: "notebook-pen" },
      { key: "guidelines.write", label: "Change brand guidelines", art: "paintbrush" },
      { key: "catalog.write", label: "Change products and services", art: "package" },
      { key: "audience.write", label: "Change customer groups", art: "users" },
      { key: "knowledge.read", label: "See the knowledge library", art: "library" },
      { key: "knowledge.write", label: "Change the knowledge library", art: "notebook-pen" },
    ],
  },
  {
    title: "Planning and content",
    art: "palette",
    about: "Goals, plans, posts and publishing.",
    rights: [
      { key: "objectives.write", label: "Set goals", art: "target" },
      { key: "planning.write", label: "Plan campaigns and the calendar", art: "calendar" },
      { key: "creative.write", label: "Make posts, pictures and videos", art: "palette" },
      { key: "actions.execute", label: "Publish and send", art: "rocket" },
    ],
  },
  {
    title: "Approvals",
    art: "badge-check",
    about: "Saying yes or no before things go out.",
    rights: [
      { key: "approvals.decide", label: "Approve or turn down requests", art: "inbox" },
      { key: "content.approve", label: "Approve content", art: "badge-check" },
      { key: "strategy.approve", label: "Approve strategies", art: "compass" },
      { key: "claims.approve", label: "Approve claims in content", art: "message-quote" },
      { key: "facts.confirm", label: "Confirm facts", art: "list-checks" },
    ],
  },
  {
    title: "Money and ads",
    art: "coins",
    about: "Spending, ads and payments.",
    rights: [
      { key: "budget.manage", label: "Create and raise budgets", art: "coins" },
      { key: "ads.manage", label: "Run ads", art: "megaphone" },
      { key: "payments.manage", label: "Choose where payments go", art: "wallet" },
      { key: "ingestion_keys.manage", label: "Manage keys for sending orders", art: "key" },
    ],
  },
  {
    title: "Customers",
    art: "contact",
    about: "People's names, emails and phone numbers.",
    rights: [
      { key: "contacts.read", label: "See contacts", art: "contact" },
      { key: "contacts.manage", label: "Change contacts", art: "mail" },
      { key: "contacts.export", label: "Download contacts", art: "archive" },
    ],
  },
  {
    title: "Results and data",
    art: "trending-up",
    about: "Numbers, reports and connected apps.",
    rights: [
      { key: "analytics.read", label: "See results", art: "trending-up" },
      { key: "reports.write", label: "Make and change reports", art: "chart-column" },
      { key: "data.manage", label: "Manage data sources and uploads", art: "flask-conical" },
      { key: "integrations.manage", label: "Connect and disconnect apps", art: "plug" },
    ],
  },
  {
    title: "AI controls",
    art: "bot",
    about: "How far the AI may go on its own.",
    rights: [
      { key: "governance.manage", label: "Change rules and pauses", art: "shield-check" },
      { key: "autonomy.manage", label: "Change how much the AI does alone", art: "bot" },
    ],
  },
];

/** Rights in the order the Roles page lists them (group by group), not the API's order; unknown keys last. */
export function rightsInOrder(keys: readonly string[]): string[] {
  const order = RIGHT_GROUPS.flatMap((g) => g.rights.map((r) => r.key));
  const at = (k: string) => (order.indexOf(k) === -1 ? order.length : order.indexOf(k));
  return [...keys].sort((a, b) => at(a) - at(b));
}

export function rightLabel(key: string): string {
  for (const g of RIGHT_GROUPS) {
    const found = g.rights.find((r) => r.key === key);
    if (found) return found.label;
  }
  return key;
}

/** What this person holds: their built-in role's rights, or their own role's current rights. */
export function myRights(roles: RolesOut, me: Pick<Member, "role" | "custom_role_id"> | undefined): ReadonlySet<string> {
  if (!me) return new Set();
  if (me.role === "custom") {
    return new Set(roles.custom.find((r) => r.id === me.custom_role_id && r.status === "active")?.permissions ?? []);
  }
  return new Set(roles.built_in.find((r) => r.name === me.role)?.permissions ?? []);
}

/** A role picked in a form: a built-in name, or "custom:<id>" for one of the business's roles. */
export function roleChoice(member: Pick<Member, "role" | "custom_role_id">): string {
  return member.role === "custom" ? `custom:${member.custom_role_id ?? ""}` : member.role;
}

export function parseRoleChoice(value: string): { role: Role } | { custom_role_id: string } | null {
  if (value.startsWith("custom:")) {
    const id = value.slice("custom:".length);
    return /^[0-9a-f-]{36}$/i.test(id) ? { custom_role_id: id } : null;
  }
  return ROLES.some((r) => r.value === value) ? { role: value as Role } : null;
}

/** A role may be given only by someone holding every right in it (the API checks again). */
export function canGive(rights: readonly string[], mine: ReadonlySet<string>): boolean {
  return rights.every((r) => mine.has(r));
}

/**
 * What everyone on the team can see: the viewer role's rights. Every own role holds them too
 * (the API adds them, `OWN_ROLE_BASE`), because the brand's pages are built on them.
 */
const SEE: readonly string[] = ["org.read", "members.read", "brand.read", "company.read", "knowledge.read", "analytics.read"];

/** The rights every own role holds, shown ticked and fixed in the role builder. */
export const BASE_RIGHTS: readonly string[] = SEE;

/**
 * Ready-made starting points for a new role. Picking one ticks its rights; the person then
 * adds or takes away what they like. None holds a Super Admin-only right.
 */
export const ROLE_STARTERS: readonly { id: string; name: string; hint: string; art: ArtName; rights: readonly string[] }[] = [
  {
    id: "writer",
    name: "Content writer",
    hint: "Makes posts and plans them. Can't publish.",
    art: "palette",
    rights: [...SEE, "creative.write", "planning.write", "knowledge.write"],
  },
  {
    id: "social",
    name: "Social media manager",
    hint: "Makes, plans and publishes posts.",
    art: "megaphone",
    rights: [...SEE, "creative.write", "planning.write", "objectives.write", "actions.execute"],
  },
  {
    id: "ads",
    name: "Ads manager",
    hint: "Runs ads and reads the results. No budgets.",
    art: "target",
    rights: [...SEE, "ads.manage", "actions.execute", "reports.write"],
  },
  {
    id: "reviewer",
    name: "Reviewer",
    hint: "Approves content before it goes out.",
    art: "badge-check",
    rights: [...SEE, "approvals.decide", "content.approve", "claims.approve", "facts.confirm"],
  },
  {
    id: "care",
    name: "Customer care",
    hint: "Looks after contacts and their messages.",
    art: "message-circle",
    rights: [...SEE, "contacts.read", "contacts.manage"],
  },
  {
    id: "blank",
    name: "Start from scratch",
    hint: "Only sees things. You add the rest.",
    art: "sparkles",
    rights: SEE,
  },
];
