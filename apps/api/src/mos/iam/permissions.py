"""Static role → permission matrix (v1). Custom roles arrive in P9 (E9.1).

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
        # Issuing, rotating and revoking a brand's keys for its signed orders API (7.6.1).
        "ingestion_keys.manage",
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
    # brand's systems send orders with (backlog 7.6.1).
    "admin": PERMISSIONS
    - {"org.delete", "org.export", "budget.manage", "brand.site_read", "ingestion_keys.manage"},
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
