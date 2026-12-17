/**
 * Brand-level navigation. A module appears here only once its page and backend both work
 * (CLAUDE.md constraint 13); later modules are added by the PR that ships them.
 */
export interface NavItem {
  segment: string;
  label: string;
  /** Roles that can open the page; undefined means every member. */
  roles?: readonly string[];
}

export const NAV: readonly NavItem[] = [
  { segment: "home", label: "Home" },
  { segment: "approvals", label: "Approvals" },
  { segment: "autonomy", label: "Autonomy" },
  { segment: "pauses", label: "Pause switches" },
  { segment: "policies", label: "Policy rules" },
  { segment: "budgets", label: "Budgets" },
  { segment: "workflows", label: "Workflows" },
  { segment: "workforce", label: "AI workforce" },
  { segment: "company", label: "Company profile" },
  { segment: "guidelines", label: "Brand guidelines" },
  { segment: "claims", label: "Approved claims" },
  { segment: "assets", label: "Assets" },
  { segment: "catalog", label: "Products" },
  { segment: "audiences", label: "Audiences" },
  { segment: "objectives", label: "Objectives" },
  { segment: "knowledge", label: "Knowledge" },
  { segment: "research", label: "Research" },
  { segment: "opportunities", label: "Opportunities" },
  { segment: "strategy", label: "Strategy" },
  { segment: "campaigns", label: "Campaigns" },
  { segment: "calendar", label: "Calendar" },
  { segment: "studio", label: "Studio" },
  { segment: "community", label: "Community" },
  { segment: "conversations", label: "Conversations" },
  { segment: "website", label: "Website" },
  { segment: "contacts", label: "Contacts", roles: ["owner", "admin", "marketer"] },
  { segment: "email", label: "Email" },
  { segment: "whatsapp", label: "WhatsApp" },
  { segment: "ads", label: "Ads" },
  { segment: "analytics", label: "Analytics" },
  { segment: "costs", label: "Costs" },
  { segment: "integrations", label: "Integrations" },
  { segment: "team", label: "Team" },
  { segment: "export", label: "Export & delete", roles: ["owner"] },
  { segment: "audit", label: "Audit log", roles: ["owner", "admin", "approver", "analyst"] },
];

export function visibleNav(role: string): NavItem[] {
  return NAV.filter((item) => !item.roles || item.roles.includes(role));
}
