"""Black-box sweeps of every route in the OpenAPI document, beside the tenant isolation
suite (``test_blackbox_isolation``, whose helpers and seeded organization these reuse), so a
new route is covered as soon as it is mounted:

* **Another brand of the same organization.** Row-level security separates organizations,
  not brands: a member limited to one brand is kept from the others by code alone. As an
  admin limited to a second brand, every route is called with the first brand in the path
  (refused), and with the second brand in the path and the first brand's resource ids (denied).
  No answer carries the first brand's ids, and none of its rows changes.
* **Values at the edges.** As the owner, every route is called with text holding a NUL
  character, numbers beyond 64 bits and dates at both ends of the calendar. Whatever the
  answer, it is never a server error: these are the caller's values, not a fault.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.db import Base
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import add_member, user_id_of
from tests.test_blackbox_isolation import (
    API,
    FILTERS,
    MARKER,
    OK_DENIALS,
    SEED,
    SIGNED_ONLY,
    TENANT_TABLES,
    UNSCOPED,
    UUID_TEXT,
    BodyMaker,
    Tenant,
    call,
    client,  # noqa: F401 (the fixture)
    ids_by_field,
    openapi,
    resolve,
    routes_of,
    rows_of,
    seed_key,
    seeded_team,
)

BRAND_TABLES = [t for t in TENANT_TABLES if "brand_id" in Base.metadata.tables[t].c]
# A reply's idempotency key is the caller's own and unique in the organization: the same
# key from another brand is refused as taken, and says nothing more.
KEY_TAKEN = "idempotency_conflict"


async def brand_digest(db: DbHandles, brand_id: str) -> dict[str, str]:
    """A digest of every row that names the brand, per table."""
    digests: dict[str, str] = {}
    async with db.owner_engine.connect() as conn:
        for table in BRAND_TABLES:
            digest = await conn.scalar(
                text(
                    f"SELECT count(*)::text || ':' || coalesce(md5(string_agg(t::text, '|' "  # noqa: S608
                    f"ORDER BY t::text)), '') FROM {table} t WHERE t.brand_id = :b"
                ),
                {"b": UUID(brand_id)},
            )
            digests[table] = str(digest)
    return digests


@pytest.mark.integration
async def test_a_member_of_one_brand_reaches_nothing_of_another(
    client: AsyncClient,  # noqa: F811
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    spec = openapi()
    first = await seeded_team(client, test_db, s3_store)
    made = await client.post(
        f"{API}/orgs/{first.org_id}/brands", json={"name": "Second"}, headers=first.headers
    )
    assert made.status_code == 201, made.text
    second = str(made.json()["id"])
    owner_id = await user_id_of(client, first.sub)
    sub, _ = await add_member(test_db, UUID(first.org_id), owner_id, "admin", [UUID(second)])
    limited = Tenant(sub, first.org_id, second)

    rows = await rows_of(test_db, first.org_id)
    # Ids that are the first brand's alone: not the organization's, its people or the new brand.
    shared = {first.org_id, second, *rows.get("membership", []), *rows.get("custom_role", [])}
    first_ids = {i for ids in rows.values() for i in ids} - shared
    before = await brand_digest(test_db, first.brand_id)
    maker = BodyMaker(spec, ids_by_field(rows, second))
    failures: list[str] = []

    for r in routes_of(spec):
        if r.key in UNSCOPED or "brand_id" not in r.params:
            continue
        variants = [("their_brand", first.brand_id)]
        if r.resource_params():
            variants.append(("their_ids", second))
        for variant, brand_id in variants:
            path = resolve(r, limited, brand_id, rows, random_ids=True)
            assert path is not None
            try:
                resp, sent = await call(
                    client, r, path, limited.headers, maker, SEED.get(seed_key(r))
                )
            except Exception as exc:
                failures.append(f"{variant} {r.method} {path}: raised {exc!r:.200}")
                continue
            if r.path.startswith(SIGNED_ONLY):
                allowed = resp.status_code == 401
            elif variant == "their_brand":
                # 403 where an admin lacks the route's permission in any brand.
                allowed = resp.status_code in (403, 404)
            else:
                allowed = (
                    resp.status_code in OK_DENIALS
                    or (r.key in FILTERS and resp.text == "[]")
                    or (resp.status_code == 409 and resp.json().get("code") == KEY_TAKEN)
                )
            if not allowed:
                failures.append(f"{variant} {r.method} {path}: {resp.status_code} {resp.text:.200}")
            echoed = set(UUID_TEXT.findall(path)) | set(UUID_TEXT.findall(sent))
            leaked = (set(UUID_TEXT.findall(resp.text)) & first_ids) - echoed
            if leaked or (MARKER in resp.text and MARKER not in sent):
                failures.append(f"{variant} {r.method} {path}: carries the other brand's data")

    after = await brand_digest(test_db, first.brand_id)
    assert failures == []
    assert sorted(t for t in before if before[t] != after[t]) == []


class EdgeMaker(BodyMaker):
    """``BodyMaker`` with one kind of value pushed to its edge (``mode``)."""

    def __init__(self, spec: Mapping[str, Any], ids: Mapping[str, str], mode: str) -> None:
        super().__init__(spec, ids)
        self.mode = mode

    def make(self, schema: Mapping[str, Any], name: str = "", depth: int = 0) -> Any:
        fixed = "enum" in schema or "const" in schema
        if self.mode == "number" and schema.get("type") == "integer" and not fixed:
            if "maximum" in schema:
                return int(schema["maximum"])
            if "exclusiveMaximum" in schema:
                return int(schema["exclusiveMaximum"]) - 1
            return 2**63
        return super().make(schema, name, depth)

    def _string(self, schema: Mapping[str, Any], name: str) -> str:
        fmt = schema.get("format")
        if self.mode in ("far", "early") and fmt in ("date", "date-time"):
            day = "9999-12-31" if self.mode == "far" else "0001-01-01"
            return day if fmt == "date" else f"{day}T00:00:00Z"
        value = super()._string(schema, name)
        plain = not fmt and "pattern" not in schema and not name.endswith(("email", "url"))
        if self.mode == "nul" and plain and name not in ("currency", "timezone", "language"):
            value = "a\x00b" + value
            return value[: int(schema["maxLength"])] if "maxLength" in schema else value
        return value


def query_for(route_parameters: list[Mapping[str, Any]], maker: EdgeMaker) -> dict[str, str]:
    values: dict[str, str] = {}
    for p in route_parameters:
        if p.get("in") != "query":
            continue
        value = maker.make(p.get("schema", {}), str(p["name"]))
        if isinstance(value, str | int) and not isinstance(value, bool):
            values[str(p["name"])] = str(value)
    return values


# Not swept: they change the whole organization for the calls that follow.
_SKIPPED = ("/deletion", "/pauses", "/admin/")


@pytest.mark.integration
async def test_values_at_the_edges_are_never_a_server_error(
    client: AsyncClient,  # noqa: F811
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    spec = openapi()
    owner = await seeded_team(client, test_db, s3_store)
    rows = await rows_of(test_db, owner.org_id)
    ids = ids_by_field(rows, owner.brand_id)
    failures: list[str] = []
    for mode in ("nul", "number", "far", "early"):
        maker = EdgeMaker(spec, ids, mode)
        for r in routes_of(spec):
            if r.key in UNSCOPED or "org_id" not in r.params:
                continue
            if any(part in r.path for part in _SKIPPED):
                continue
            path = resolve(r, owner, owner.brand_id, rows, random_ids=True)
            assert path is not None
            try:
                if r.method == "GET":
                    query = query_for(r.operation.get("parameters", []), maker)
                    if not query:
                        continue
                    resp = await client.get(path, params=query, headers=owner.headers)
                    sent = json.dumps(query)
                else:
                    resp, sent = await call(client, r, path, owner.headers, maker)
            except Exception as exc:
                failures.append(f"{mode} {r.key}: raised {exc!r:.200}")
                continue
            if resp.status_code >= 500:
                failures.append(f"{mode} {r.key}: {resp.status_code} with {sent:.200}")
    assert failures == []
