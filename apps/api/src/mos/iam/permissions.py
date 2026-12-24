"""Static role → permission matrix (v1), and the rules custom roles follow (backlog 9.1.2).

Permission keys are ``resource.action``. The matrix is code so it is reviewed, versioned
and covered by tests; it is never decided by a model.
"""

from typing import Final

PERMISSIONS: Final[frozenset[str]] = frozenset(
    {
        "org.read",
        "org.update",
        "org.delete",
        "org.export",
        "members.read",
        "members.manage",
        "brand.read",
        "brand.manage",
        "brand.site_read",
        "company.read",
        "company.write",
        "guidelines.write",
        "creative.write",
        "claims.approve",
        "strategy.approve",
        "content.approve",
        "catalog.write",
        "audience.write",
        "objectives.write",
        "knowledge.read",
        "knowledge.write",
        "planning.write",
        "facts.confirm",
        "audit.read",
        "governance.manage",
        "autonomy.manage",
        "budget.manage",
        "approvals.decide",
        "analytics.read",
        "data.manage",
        # Saved report definitions (backlog 9.3.1); reading and running them is
        # analytics.read.
        "reports.write",
        "actions.execute",
        "ads.manage",
        "integrations.manage",
        # People's email addresses and phone numbers, and their consent (backlog 6.5.1).
        "contacts.read",
        "contacts.manage",
        # Downloading a brand's contacts as a file: owners and admins (marketers keep
        # contacts on screen but do not take them away in bulk).
        "contacts.export",
        # Issuing, rotating and revoking a brand's keys for its signed orders API (7.6.1).
        "ingestion_keys.manage",
        # Naming the UPI ID a brand's payment links pay into (backlog EP.1).
        "payments.manage",
    }
)

_READ: Final = frozenset(
    {"org.read", "members.read", "brand.read", "company.read", "knowledge.read", "analytics.read"}
)
_WRITE_CONTENT: Final = frozenset(
    {
        "company.write",
        "guidelines.write",
        "catalog.write",
        "audience.write",
        "objectives.write",
        "knowledge.write",
        # Opportunities now; strategy drafts, campaigns and the calendar later in P3.
        "planning.write",
        # The asset library now; briefs, master content and adaptations later in P4.
        "creative.write",
    }
)

ROLE_PERMISSIONS: Final[dict[str, frozenset[str]]] = {
    "owner": PERMISSIONS,
    # Exporting everything (people's details included) is for owners only, and so is
    # confirming the brand's own website for reading (backlog 3.2.1), and issuing the keys a
    # brand's systems send orders with (backlog 7.6.1), and naming where a brand's payment
    # links pay into (backlog EP.1).
    "admin": PERMISSIONS
    - {
        "org.delete",
        "org.export",
        "budget.manage",
        "brand.site_read",
        "ingestion_keys.manage",
        "payments.manage",
    },
    # Marketers run publishing and ad actions themselves (still through the Action Gateway),
    # and keep the contacts their email and WhatsApp campaigns go to. Contacts are people's
    # details: approvers, analysts and viewers do not see them.
    "marketer": _READ
    | _WRITE_CONTENT
    | {"actions.execute", "ads.manage", "contacts.read", "contacts.manage", "reports.write"},
    "approver": _READ
    | {
        "approvals.decide",
        "claims.approve",
        "strategy.approve",
        "content.approve",
        "facts.confirm",
        "audit.read",
    },
    # Analysts own measurement inputs: data sources and manual metric uploads.
    "analyst": _READ | {"audit.read", "data.manage", "reports.write"},
    "viewer": _READ,
}

ROLES: Final[tuple[str, ...]] = tuple(ROLE_PERMISSIONS)

# Roles that must sign in with MFA (SECURITY_AND_GOVERNANCE.md §2): granting one needs a
# recent second factor from the person granting it (MFA step-up).
PRIVILEGED_ROLES: Final[frozenset[str]] = frozenset({"owner", "admin", "approver"})


def permissions_for(role: str) -> frozenset[str]:
    try:
        return ROLE_PERMISSIONS[role]
    except KeyError:
        return frozenset()


# A member holds either one of the built-in roles or ``custom``: then an organization's
# own named role (``custom_role``) gives the permissions.
CUSTOM: Final = "custom"
MEMBER_ROLES: Final[tuple[str, ...]] = (*ROLES, CUSTOM)

# Held by owners alone: a custom role can never include them, whoever creates it.
OWNER_ONLY_PERMISSIONS: Final[frozenset[str]] = PERMISSIONS - frozenset().union(
    *(perms for role, perms in ROLE_PERMISSIONS.items() if role != "owner")
)

# Held by a privileged built-in role and by no other built-in role. A custom role with any
# of them is privileged: creating or widening it, and granting it, needs MFA step-up as
# granting the built-in privileged roles does.
PRIVILEGED_PERMISSIONS: Final[frozenset[str]] = frozenset().union(
    *(perms for role, perms in ROLE_PERMISSIONS.items() if role in PRIVILEGED_ROLES)
) - frozenset().union(
    *(perms for role, perms in ROLE_PERMISSIONS.items() if role not in PRIVILEGED_ROLES)
)


# The rights every own role holds, whatever else it gives: the viewer's reads. The brand's
# pages (the frame, Home, Team, Studio, Calendar, Results, ...) are built for people who can
# at least see the account, its brands, the team, the business details, the knowledge library
# and the results, as every built-in role can; a role without them would open no page at all.
# The API adds them when a role is made or changed, and to older roles when they are read.
OWN_ROLE_BASE: Final[frozenset[str]] = ROLE_PERMISSIONS["viewer"]


def privileged(permissions: frozenset[str]) -> bool:
    return not permissions.isdisjoint(PRIVILEGED_PERMISSIONS)
