/**
 * Team: members and invitations (backlog 1.2.5). The API checks every rule again; these
 * helpers only decide what to show.
 */
import type { components } from "@mos/api-client";

export type Member = components["schemas"]["MemberOut"];
export type Invitation = components["schemas"]["InvitationOut"];
/** A built-in role, the ones this page grants (custom roles, backlog 9.1.2, are not shown yet). */
export type Role = components["schemas"]["InvitationOut"]["role"];

/** Roles with `members.manage` (mos.iam.permissions). */
export const MANAGING_ROLES: readonly string[] = ["owner", "admin"];

/** Roles that need a recent second factor to grant (MFA step-up). */
export const PRIVILEGED_ROLES: readonly string[] = ["owner", "admin", "approver"];

export const ROLES: readonly { value: Role; label: string; hint: string }[] = [
  { value: "owner", label: "Owner", hint: "Everything, including deleting the organization and budgets." },
  { value: "admin", label: "Admin", hint: "Everything except deleting the organization and budgets." },
  { value: "marketer", label: "Marketer", hint: "Edits company and brand content, runs publishing and ads." },
  { value: "approver", label: "Approver", hint: "Decides approvals, approves statements and facts, reads the activity history." },
  { value: "analyst", label: "Analyst", hint: "Manages data sources and uploads, reads the activity history." },
  { value: "viewer", label: "Viewer", hint: "Reads everything, changes nothing." },
];

export function roleLabel(role: string): string {
  return ROLES.find((r) => r.value === role)?.label ?? role;
}

/** The roles this person may give: only owners make owners. */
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
    default:
      return null;
  }
}
