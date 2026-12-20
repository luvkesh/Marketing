/**
 * Team: members and invitations (backlog 1.2.5). The API checks every rule again; these
 * helpers only decide what to show.
 */
import type { components } from "@mos/api-client";

export type Member = components["schemas"]["MemberOut"];
export type Invitation = components["schemas"]["InvitationOut"];
/** A built-in role. A member may instead hold one of the business's own roles ("custom"). */
export type Role = components["schemas"]["InvitationOut"]["role"];
export type RolesOut = components["schemas"]["RolesOut"];
export type CustomRole = components["schemas"]["CustomRoleOut"];

/** Roles with `members.manage` (mos.iam.permissions). */
export const MANAGING_ROLES: readonly string[] = ["owner", "admin"];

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

/** "All brands", or the named brands ("Unknown brand" for one this page cannot see). */
export function brandSummary(brandIds: string[] | null, brandName: (id: string) => string | undefined): string {
  if (brandIds === null) return "All brands";
  return brandIds.map((id) => brandName(id) ?? "Unknown brand").join(", ");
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
    case "access":
      return "Rights and brands saved. They apply from their next click.";
    case "role-created":
      return "Role made. You can give it to people on the Team page.";
    case "role-saved":
      return "Role saved. Everyone who has it gets the change from their next click.";
    case "role-archived":
      return "Role retired. Nobody can be given it any more.";
    default:
      return null;
  }
}

/**
 * Every right (API permission) in plain words, grouped as the Roles page shows them. The
 * test checks this covers mos.iam.permissions.PERMISSIONS exactly.
 */
export const RIGHT_GROUPS: readonly { title: string; rights: readonly { key: string; label: string }[] }[] = [
  {
    title: "Account",
    rights: [
      { key: "org.read", label: "See the account" },
      { key: "org.update", label: "Change account settings" },
      { key: "org.export", label: "Download all the account's data" },
      { key: "org.delete", label: "Delete the account" },
      { key: "audit.read", label: "See the activity history" },
    ],
  },
  {
    title: "People",
    rights: [
      { key: "members.read", label: "See the team" },
      { key: "members.manage", label: "Invite people and change their rights" },
    ],
  },
  {
    title: "Brands and business details",
    rights: [
      { key: "brand.read", label: "See brands" },
      { key: "brand.manage", label: "Add and change brands" },
      { key: "brand.site_read", label: "Confirm the brand's own website" },
      { key: "company.read", label: "See business details" },
      { key: "company.write", label: "Change business details" },
      { key: "guidelines.write", label: "Change brand guidelines" },
      { key: "catalog.write", label: "Change products and services" },
      { key: "audience.write", label: "Change customer groups" },
      { key: "knowledge.read", label: "See the knowledge library" },
      { key: "knowledge.write", label: "Change the knowledge library" },
    ],
  },
  {
    title: "Planning and content",
    rights: [
      { key: "objectives.write", label: "Set goals" },
      { key: "planning.write", label: "Plan campaigns and the calendar" },
      { key: "creative.write", label: "Make posts, pictures and videos" },
      { key: "actions.execute", label: "Publish and send" },
    ],
  },
  {
    title: "Approvals",
    rights: [
      { key: "approvals.decide", label: "Approve or turn down requests" },
      { key: "content.approve", label: "Approve content" },
      { key: "strategy.approve", label: "Approve strategies" },
      { key: "claims.approve", label: "Approve claims in content" },
      { key: "facts.confirm", label: "Confirm facts" },
    ],
  },
  {
    title: "Money and ads",
    rights: [
      { key: "budget.manage", label: "Create and raise budgets" },
      { key: "ads.manage", label: "Run ads" },
      { key: "payments.manage", label: "Choose where payments go" },
      { key: "ingestion_keys.manage", label: "Manage keys for sending orders" },
    ],
  },
  {
    title: "Customers",
    rights: [
      { key: "contacts.read", label: "See contacts" },
      { key: "contacts.manage", label: "Change contacts" },
      { key: "contacts.export", label: "Download contacts" },
    ],
  },
  {
    title: "Results and data",
    rights: [
      { key: "analytics.read", label: "See results" },
      { key: "reports.write", label: "Make and change reports" },
      { key: "data.manage", label: "Manage data sources and uploads" },
      { key: "integrations.manage", label: "Connect and disconnect apps" },
    ],
  },
  {
    title: "AI controls",
    rights: [
      { key: "governance.manage", label: "Change rules and pauses" },
      { key: "autonomy.manage", label: "Change how much the AI does alone" },
    ],
  },
];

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
