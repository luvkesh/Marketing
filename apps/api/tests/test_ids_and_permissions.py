import time

from mos.core.ids import uuid7
from mos.iam.permissions import PERMISSIONS, ROLE_PERMISSIONS, permissions_for


def test_uuid7_version_variant_and_order() -> None:
    first = uuid7()
    time.sleep(0.002)
    second = uuid7()
    assert first.version == 7
    assert first.variant == "specified in RFC 4122"
    assert first < second
    assert len({uuid7() for _ in range(10_000)}) == 10_000


def test_role_matrix_only_uses_known_permissions() -> None:
    for role, perms in ROLE_PERMISSIONS.items():
        assert perms <= PERMISSIONS, role


def test_role_matrix_key_properties() -> None:
    assert permissions_for("owner") == PERMISSIONS
    assert "budget.manage" not in permissions_for("admin")
    # Only owners issue the keys a brand's systems sign orders with (backlog 7.6.1).
    assert {r for r, p in ROLE_PERMISSIONS.items() if "ingestion_keys.manage" in p} == {"owner"}
    assert "org.delete" not in permissions_for("admin")
    for role in ("marketer", "analyst", "viewer"):
        assert "governance.manage" not in permissions_for(role)
        assert "autonomy.manage" not in permissions_for(role)
        assert "members.manage" not in permissions_for(role)
    assert permissions_for("viewer") <= permissions_for("marketer")
    # Measurement inputs are managed by owners, admins and analysts only.
    assert {r for r, p in ROLE_PERMISSIONS.items() if "data.manage" in p} == {
        "owner",
        "admin",
        "analyst",
    }
    # Executing actions (through the Action Gateway) and connecting integrations.
    holders = {
        key: {r for r, p in ROLE_PERMISSIONS.items() if key in p}
        for key in (
            "actions.execute",
            "ads.manage",
            "integrations.manage",
            "contacts.read",
            "contacts.manage",
            "reports.write",
        )
    }
    assert holders == {
        "actions.execute": {"owner", "admin", "marketer"},
        "ads.manage": {"owner", "admin", "marketer"},
        "integrations.manage": {"owner", "admin"},
        # People's details: not approvers, analysts or viewers.
        "contacts.read": {"owner", "admin", "marketer"},
        "contacts.manage": {"owner", "admin", "marketer"},
        # Saved reports: analysts and marketers, not approvers or viewers.
        "reports.write": {"owner", "admin", "marketer", "analyst"},
    }
    assert permissions_for("unknown") == frozenset()
