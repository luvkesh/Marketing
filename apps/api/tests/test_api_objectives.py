from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from tests.conftest import DbHandles
from tests.helpers import (
    add_member,
    auth,
    first_brand,
    make_client,
    new_org,
    new_sub,
    user_id_of,
)

pytestmark = pytest.mark.integration

OBJ = {"priority": 2, "timeframe_start": "2027-01-01", "timeframe_end": "2027-12-31"}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def setup(client: AsyncClient) -> tuple[dict[str, str], str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    return auth(owner), f"/api/v1/orgs/{org['id']}/brands/{brand}"


async def _objective(
    client: AsyncClient, h: dict[str, str], base: str, name: str, category: str
) -> str:
    r = await client.post(
        f"{base}/objectives", json={**OBJ, "name": name, "category": category}, headers=h
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def test_weights_follow_reference_mock(
    client: AsyncClient, setup: tuple[dict[str, str], str]
) -> None:
    h, base = setup
    names = [
        ("Brand awareness", "brand_awareness"),
        ("Engagement", "engagement"),
        ("Revenue growth", "sales"),
        ("Profitability", "profitability"),
        ("Customer retention", "retention"),
    ]
    ids = [await _objective(client, h, base, n, c) for n, c in names]
    raw = dict(zip(ids, [5, 5, 100, 100, 70], strict=True))
    r = await client.put(f"{base}/objective-weights", json={"raw_weights": raw}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == 1
    assert body["raw_total"] == 280
    shown = {i["objective_name"]: i["display_percent"] for i in body["items"]}
    assert shown == {
        "Brand awareness": "1.8",
        "Engagement": "1.8",
        "Revenue growth": "35.7",
        "Profitability": "35.7",
        "Customer retention": "25.0",
    }
    r2 = await client.put(
        f"{base}/objective-weights", json={"raw_weights": {**raw, ids[0]: 50}}, headers=h
    )
    assert r2.json()["version"] == 2
    assert (await client.get(f"{base}/objective-weights", headers=h)).json()["version"] == 2


async def test_weight_validation(client: AsyncClient, setup: tuple[dict[str, str], str]) -> None:
    h, base = setup
    a = await _objective(client, h, base, "A", "sales")
    b = await _objective(client, h, base, "B", "engagement")
    missing = await client.put(
        f"{base}/objective-weights", json={"raw_weights": {a: 10}}, headers=h
    )
    assert missing.json()["code"] == "weights_must_cover_active_objectives"
    zero = await client.put(
        f"{base}/objective-weights", json={"raw_weights": {a: 0, b: 0}}, headers=h
    )
    assert zero.json()["code"] == "invalid_weights"
    paused = {**OBJ, "name": "B", "category": "engagement", "status": "paused"}
    await client.put(f"{base}/objectives/{b}", json=paused, headers=h)
    only_active = await client.put(
        f"{base}/objective-weights", json={"raw_weights": {a: 30}}, headers=h
    )
    assert only_active.status_code == 200
    assert only_active.json()["items"][0]["display_percent"] == "100.0"


async def test_targets_and_completeness(
    client: AsyncClient, setup: tuple[dict[str, str], str]
) -> None:
    h, base = setup
    oid = await _objective(client, h, base, "Cut CAC", "cac_reduction")
    url = f"{base}/objectives/{oid}/targets"
    cases = [
        ({"kpi_key": "made_up", "target_value": 1}, "unknown_kpi"),
        ({"kpi_key": "cac", "target_value": 900, "currency": "INR"}, "baseline_required"),
        (
            {"kpi_key": "cac", "baseline_value": 1000, "target_value": 1100, "currency": "INR"},
            "target_not_an_improvement",
        ),
        ({"kpi_key": "cac", "baseline_value": 1000, "target_value": 900}, "currency_required"),
        (
            {
                "kpi_key": "cac",
                "baseline_value": 1000,
                "target_value": 900,
                "floor_value": 800,
                "currency": "INR",
            },
            "floor_beyond_target",
        ),
        # Bug sweep: a currency on a count, and fractions of a paisa, are refused.
        (
            {
                "kpi_key": "mer",
                "target_value": 5,
                "baseline_unavailable_reason": "new",
                "currency": "USD",
            },
            "currency_not_money",
        ),
        (
            {
                "kpi_key": "cac",
                "baseline_value": "1000.555",
                "target_value": 900,
                "currency": "INR",
            },
            "too_many_decimals",
        ),
    ]
    for body, code in cases:
        r = await client.put(url, json=body, headers=h)
        assert (r.status_code, r.json()["code"]) == (422, code), body

    objective = (await client.get(f"{base}/objectives", headers=h)).json()[0]
    assert objective["missing"] == ["kpi_target", "operating_constraints"]

    ok = await client.put(
        url,
        json={
            "kpi_key": "cac",
            "is_primary": True,
            "baseline_value": "1000",
            "target_value": "850",
            "floor_value": "950",
            "currency": "INR",
        },
        headers=h,
    )
    assert ok.status_code == 200, ok.text
    unknown_baseline = await client.put(
        url,
        json={
            "kpi_key": "mer",
            "target_value": "4.0",
            "baseline_unavailable_reason": "no attribution data yet",
        },
        headers=h,
    )
    assert unknown_baseline.status_code == 200
    await client.put(
        f"{base}/objectives/{oid}",
        json={
            **OBJ,
            "name": "Cut CAC",
            "category": "cac_reduction",
            "constraints": [{"kind": "budget", "description": "No more than INR 5L per month"}],
        },
        headers=h,
    )
    objective = (await client.get(f"{base}/objectives", headers=h)).json()[0]
    # Bug sweep (T1-04): a target that says why it has no starting point is complete, as
    # the form offers; only a target with neither a number nor a reason still needs one.
    assert objective["missing"] == []
    assert [t["kpi_key"] for t in objective["targets"]] == ["cac", "mer"]


async def test_percent_targets_stay_within_a_hundred(
    client: AsyncClient, setup: tuple[dict[str, str], str]
) -> None:
    """Bug sweep (T1-06): a conversion rate of 150% is refused; net sentiment, a difference,
    may be negative but not under -100%."""
    h, base = setup
    oid = await _objective(client, h, base, "Convert", "sales")
    url = f"{base}/objectives/{oid}/targets"
    why = {"baseline_unavailable_reason": "no analytics yet"}
    for body in (
        {"kpi_key": "conversion_rate", "target_value": "150", **why},
        {"kpi_key": "conversion_rate", "target_value": "-1", **why},
        {
            "kpi_key": "conversion_rate",
            "baseline_value": "2",
            "target_value": "3",
            "floor_value": "-5",
        },
        {"kpi_key": "net_sentiment", "target_value": "-101", **why},
    ):
        r = await client.put(url, json=body, headers=h)
        assert (r.status_code, r.json()["code"]) == (422, "percent_out_of_range"), body
    for body in (
        {"kpi_key": "conversion_rate", "target_value": "100", **why},
        {"kpi_key": "net_sentiment", "baseline_value": "-20", "target_value": "10"},
    ):
        r = await client.put(url, json=body, headers=h)
        assert r.status_code == 200, r.text


async def test_a_target_can_be_removed(
    client: AsyncClient, setup: tuple[dict[str, str], str], test_db: DbHandles
) -> None:
    """Bug sweep (T1-05): a mistaken target is removed, audited with what it was; removing
    it again, or from a goal of another brand, is 404."""
    h, base = setup
    oid = await _objective(client, h, base, "Convert", "sales")
    url = f"{base}/objectives/{oid}/targets"
    put = await client.put(
        url,
        json={"kpi_key": "ctr", "target_value": "4", "baseline_unavailable_reason": "new"},
        headers=h,
    )
    assert put.status_code == 200, put.text
    gone = await client.delete(f"{url}/ctr", headers=h)
    assert gone.status_code == 204, gone.text
    objective = (await client.get(f"{base}/objectives", headers=h)).json()[0]
    assert objective["targets"] == []
    again = await client.delete(f"{url}/ctr", headers=h)
    assert again.status_code == 404
    async with test_db.owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT data FROM audit_event WHERE action = 'kpi_target.deleted'"
                    " AND entity_id = :id"
                ),
                {"id": UUID(put.json()["id"])},
            )
        ).one()
    assert (row.data["kpi_key"], row.data["target"]) == ("ctr", "4.000000")

    # Another business's owner cannot remove it.
    other = new_sub()
    other_org = await new_org(client, other)
    other_brand = await first_brand(client, other, other_org["id"])
    await client.put(
        url,
        json={"kpi_key": "ctr", "target_value": "4", "baseline_unavailable_reason": "new"},
        headers=h,
    )
    foreign = await client.delete(
        f"/api/v1/orgs/{other_org['id']}/brands/{other_brand}/objectives/{oid}/targets/ctr",
        headers=auth(other),
    )
    assert foreign.status_code == 404
    still = (await client.get(f"{base}/objectives", headers=h)).json()[0]
    assert [t["kpi_key"] for t in still["targets"]] == ["ctr"]


async def test_bad_timeframe_rejected(
    client: AsyncClient, setup: tuple[dict[str, str], str]
) -> None:
    h, base = setup
    r = await client.post(
        f"{base}/objectives",
        json={**OBJ, "name": "x", "category": "sales", "timeframe_end": "2026-01-01"},
        headers=h,
    )
    assert r.status_code == 422


async def test_viewer_reads_but_cannot_write(client: AsyncClient, test_db: DbHandles) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    base = f"/api/v1/orgs/{org['id']}/brands/{brand}"
    viewer, _ = await add_member(
        test_db, UUID(org["id"]), await user_id_of(client, owner), "viewer"
    )
    assert (await client.get(f"{base}/objectives", headers=auth(viewer))).status_code == 200
    kpis = await client.get(f"{base}/kpis", headers=auth(viewer))
    assert kpis.status_code == 200
    cpc = next(k for k in kpis.json() if k["key"] == "cpc")
    assert (cpc["inputs"], cpc["decimals"]) == ({"spend": "currency", "clicks": "count"}, 2)
    body = {**OBJ, "name": "x", "category": "sales"}
    r = await client.post(f"{base}/objectives", json=body, headers=auth(viewer))
    assert r.status_code == 403
    r = await client.put(
        f"{base}/objective-weights", json={"raw_weights": {}}, headers=auth(viewer)
    )
    assert r.status_code == 403


async def test_goal_dates_are_checked_in_plain_words(
    client: AsyncClient, setup: tuple[dict[str, str], str]
) -> None:
    """Bug sweep: a goal that ends before it starts, or in the year 9999, is refused with a
    problem code the app words plainly, not a schema error."""
    h, base = setup
    backwards = await client.post(
        f"{base}/objectives",
        json={
            **OBJ,
            "name": "Backwards",
            "category": "sales",
            "timeframe_start": "2027-03-01",
            "timeframe_end": "2027-02-01",
        },
        headers=h,
    )
    assert (backwards.status_code, backwards.json()["code"]) == (422, "invalid_period")
    far = await client.post(
        f"{base}/objectives",
        json={
            **OBJ,
            "name": "Far",
            "category": "sales",
            "timeframe_start": "0001-01-01",
            "timeframe_end": "9999-12-31",
        },
        headers=h,
    )
    assert (far.status_code, far.json()["code"]) == (422, "period_out_of_range")


async def test_goal_years_count_from_the_business_s_day(
    client: AsyncClient, setup: tuple[dict[str, str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bug t4-06: at 01:30 IST on 1 Jan 2027 the form (business day) offers end dates up to
    2037; the API counted from the UTC year (2026) and refused them."""
    from mos.api import objective_routes

    class _At(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "_At":
            return cls(2026, 12, 31, 20, 0, tzinfo=UTC).astimezone(tz)

    h, base = setup
    r = await client.patch(base, json={"timezone": "Asia/Kolkata"}, headers=h)
    assert r.status_code == 200, r.text
    monkeypatch.setattr(objective_routes, "datetime", _At)
    body = {**OBJ, "name": "Ten years", "category": "sales", "timeframe_end": "2037-12-31"}
    ok = await client.post(f"{base}/objectives", json=body, headers=h)
    assert ok.status_code == 201, ok.text
    too_far = {**body, "name": "Eleven years", "timeframe_end": "2038-01-31"}
    far = await client.post(f"{base}/objectives", json=too_far, headers=h)
    assert (far.status_code, far.json()["code"]) == (422, "period_out_of_range")
    put = await client.put(
        f"{base}/objectives/{ok.json()['id']}",
        json={**body, "expected_updated_at": ok.json()["updated_at"]},
        headers=h,
    )
    assert put.status_code == 200, put.text


async def test_a_save_from_a_stale_form_is_refused_not_silently_applied(
    client: AsyncClient, setup: tuple[dict[str, str], str]
) -> None:
    """Bug t3-1: two people edit the same goal; the later save must not undo the earlier."""
    h, base = setup
    r = await client.post(
        f"{base}/objectives", json={**OBJ, "name": "Goal one", "category": "sales"}, headers=h
    )
    assert r.status_code == 201, r.text
    loaded = r.json()
    oid, seen = loaded["id"], loaded["updated_at"]
    body = {**OBJ, "category": "sales", "expected_updated_at": seen}
    a = await client.put(
        f"{base}/objectives/{oid}", json={**body, "name": "Renamed by A"}, headers=h
    )
    assert a.status_code == 200, a.text
    assert a.json()["updated_at"] != seen
    b = await client.put(
        f"{base}/objectives/{oid}",
        json={**body, "name": "Goal one", "description": "From B"},
        headers=h,
    )
    assert b.status_code == 409, b.text
    assert b.json()["code"] == "version_conflict"
    got = (await client.get(f"{base}/objectives", headers=h)).json()
    assert [o["name"] for o in got if o["id"] == oid] == ["Renamed by A"]
    # Saving again from the fresh copy works; leaving the field out keeps the old behaviour.
    fresh = {**body, "expected_updated_at": a.json()["updated_at"], "name": "B again"}
    assert (await client.put(f"{base}/objectives/{oid}", json=fresh, headers=h)).status_code == 200
    plain = {**OBJ, "category": "sales", "name": "No check"}
    assert (await client.put(f"{base}/objectives/{oid}", json=plain, headers=h)).status_code == 200


async def test_a_goal_description_is_as_long_as_the_form_allows(
    client: AsyncClient, setup: tuple[dict[str, str], str]
) -> None:
    """Bug t6-11: a 2 MB description was stored."""
    h, base = setup
    body = {**OBJ, "name": "Long", "category": "sales"}
    long = await client.post(
        f"{base}/objectives", json={**body, "description": "x" * 2001}, headers=h
    )
    assert long.status_code == 422
    ok = await client.post(
        f"{base}/objectives", json={**body, "description": "x" * 2000}, headers=h
    )
    assert ok.status_code == 201, ok.text
