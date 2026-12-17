"""Backup and restore drill checks (backlog 9.5.2).

Before a drill, ``snapshot`` records, from the live database: the migration revision, every
organization's audit chain head (newest ``seq``, its hash and time) and, per organization
and table, how many rows it holds. After the database is restored (point in time) into a
scratch environment, ``verify`` reads the restored copy and checks:

- the same migration revision;
- the audit chain of every organization in the snapshot is intact (the 1.2.6 check);
- every chain head of the snapshot is in the copy with the same hash, so nothing recorded
  before the snapshot was lost or changed;
- no table holds fewer rows for an organization than at the snapshot (rows written after
  it may add to them; deletes in between are named, not hidden);
- the data loss window: how far the copy's newest audit event is behind the snapshot's
  (the measured RPO, 0 when the copy holds everything the snapshot saw), and the restore
  time from when the operator started it (the measured RTO).

Reads only. Row counts run as the schema owner with the tenant set for each organization,
since row-level security is forced for the owner too; organizations and audit chains are
read as the auditor role, as the scheduled chain check does.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import column, func, select, text
from sqlalchemy import table as sql_table
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit

FORMAT = "mos-restore-snapshot@1"
RPO_TARGET = timedelta(minutes=15)
RTO_TARGET = timedelta(hours=4)
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


@dataclass(frozen=True)
class Head:
    seq: int
    hash: str
    at: str


@dataclass
class Snapshot:
    taken_at: str
    revision: str
    heads: dict[str, Head]
    rows: dict[str, dict[str, int]]

    def as_json(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "taken_at": self.taken_at,
            "revision": self.revision,
            "heads": {o: h.__dict__ for o, h in sorted(self.heads.items())},
            "rows": {o: dict(sorted(t.items())) for o, t in sorted(self.rows.items())},
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Snapshot":
        if data.get("format") != FORMAT:
            raise ValueError(f"not a {FORMAT} file")
        return cls(
            taken_at=str(data["taken_at"]),
            revision=str(data["revision"]),
            heads={
                o: Head(int(h["seq"]), str(h["hash"]), str(h["at"]))
                for o, h in data["heads"].items()
            },
            rows={o: {t: int(n) for t, n in tables.items()} for o, tables in data["rows"].items()},
        )


@dataclass
class Result:
    problems: list[str] = field(default_factory=list)
    organizations: int = 0
    events_checked: int = 0
    rpo_seconds: float | None = None
    rto_seconds: float | None = None

    @property
    def ok(self) -> bool:
        return not self.problems

    def as_json(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "organizations": self.organizations,
            "events_checked": self.events_checked,
            "rpo_seconds": self.rpo_seconds,
            "rpo_target_seconds": RPO_TARGET.total_seconds(),
            "rto_seconds": self.rto_seconds,
            "rto_target_seconds": RTO_TARGET.total_seconds(),
            "problems": self.problems,
        }


async def tenant_tables(owner: AsyncSession) -> list[str]:
    rows = await owner.scalars(
        text(
            "SELECT c.table_name FROM information_schema.columns c"
            " JOIN information_schema.tables t USING (table_schema, table_name)"
            " WHERE c.table_schema = 'public' AND c.column_name = 'organization_id'"
            " AND t.table_type = 'BASE TABLE' ORDER BY c.table_name"
        )
    )
    return [name for name in rows if _IDENT.fullmatch(name)]


async def _revision(session: AsyncSession) -> str:
    return str(await session.scalar(text("SELECT version_num FROM alembic_version")))


async def _org_ids(auditor: AsyncSession) -> list[UUID]:
    return list((await auditor.scalars(text("SELECT id FROM organization ORDER BY id"))).all())


async def _heads(auditor: AsyncSession) -> dict[str, Head]:
    rows = await auditor.execute(
        text(
            "SELECT DISTINCT ON (organization_id) organization_id, seq, hash, occurred_at"
            " FROM audit_event ORDER BY organization_id, seq DESC"
        )
    )
    return {str(o): Head(int(s), str(h), at.astimezone(UTC).isoformat()) for o, s, h, at in rows}


async def _counts(owner: AsyncSession, org_ids: list[UUID]) -> dict[str, dict[str, int]]:
    tables = await tenant_tables(owner)
    counts: dict[str, dict[str, int]] = {}
    for org_id in org_ids:
        await owner.execute(
            text("SELECT set_config('app.org_id', :org, true)"), {"org": str(org_id)}
        )
        per: dict[str, int] = {}
        for table in tables:
            rows = sql_table(table, column("organization_id"))
            n = await owner.scalar(
                select(func.count()).select_from(rows).where(rows.c.organization_id == org_id)
            )
            if n:
                per[table] = int(n)
        counts[str(org_id)] = per
    return counts


async def snapshot(
    owner: AsyncSession,
    auditor: AsyncSession,
    now: datetime,
    org_ids: list[UUID] | None = None,
) -> Snapshot:
    """Every organization, or only ``org_ids`` (a partial drill)."""
    orgs = org_ids if org_ids is not None else await _org_ids(auditor)
    keep = {str(o) for o in orgs}
    heads = {o: h for o, h in (await _heads(auditor)).items() if o in keep}
    return Snapshot(
        taken_at=now.astimezone(UTC).isoformat(),
        revision=await _revision(owner),
        heads=heads,
        rows=await _counts(owner, orgs),
    )


async def verify(
    owner: AsyncSession,
    auditor: AsyncSession,
    before: Snapshot,
    *,
    restore_started_at: datetime | None = None,
    now: datetime | None = None,
) -> Result:
    now = now or datetime.now(UTC)
    result = Result()
    revision = await _revision(owner)
    if revision != before.revision:
        result.problems.append(f"migration revision {revision}, snapshot {before.revision}")
    # The snapshot's organizations (every one, in a full drill).
    for org in before.rows:
        report = await audit.verify_chain(auditor, UUID(org))
        result.organizations += 1
        result.events_checked += report.events_checked
        if not report.ok:
            result.problems.append(f"audit chain of {org} broken at seq {report.first_broken_seq}")
    heads = await _heads(auditor)
    for org, head in before.heads.items():
        found = await auditor.scalar(
            text("SELECT hash FROM audit_event WHERE organization_id = :o AND seq = :s"),
            {"o": UUID(org), "s": head.seq},
        )
        if found is None:
            result.problems.append(f"audit event {org} seq {head.seq} is missing")
        elif found != head.hash:
            result.problems.append(f"audit event {org} seq {head.seq} differs")
    restored = await _counts(owner, [UUID(o) for o in before.rows])
    for org, tables in before.rows.items():
        for table, n in tables.items():
            got = restored.get(org, {}).get(table, 0)
            if got < n:
                result.problems.append(f"{table} of {org}: {got} rows, snapshot {n}")
    newest_before = max((datetime.fromisoformat(h.at) for h in before.heads.values()), default=None)
    newest_after = max(
        (datetime.fromisoformat(h.at) for o, h in heads.items() if o in before.heads),
        default=None,
    )
    if newest_before is not None:
        behind = (newest_before - newest_after) if newest_after else None
        result.rpo_seconds = max(0.0, behind.total_seconds()) if behind is not None else None
        if result.rpo_seconds is None or result.rpo_seconds > RPO_TARGET.total_seconds():
            result.problems.append(f"data loss window {result.rpo_seconds} s is over the target")
    if restore_started_at is not None:
        result.rto_seconds = (now - restore_started_at).total_seconds()
        if result.rto_seconds > RTO_TARGET.total_seconds():
            result.problems.append(f"restore took {result.rto_seconds:.0f} s, over the target")
    return result
