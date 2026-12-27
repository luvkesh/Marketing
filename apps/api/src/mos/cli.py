"""Operational commands: ``python -m mos.cli <command>``.

``db-bootstrap`` creates the application login role (member of ``mos_app``), or with
``--role relay`` the outbox relay's (member of ``mos_relay``), with ``--role purge`` the
organization purge's (member of ``mos_purge``), with ``--role platform`` the platform admin
API's (member of ``mos_platform``) or with ``--role auditor`` the audit chain check's (member
of ``mos_auditor``), and ``storage-bootstrap`` creates the local MinIO bucket.
``schedules-bootstrap`` creates or updates the Temporal schedules (the audit chain check), and
``audit-verify`` runs that check once and exits 1 if any organization's chain is broken. In
AWS the bucket comes from infrastructure code and passwords from Secrets Manager.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from mos.core.config import Settings, get_settings
from mos.core.observability import quiet_http_clients
from mos.core.storage import S3ObjectStore

_BOOTSTRAP_ROLE = """
DO $$
DECLARE
  r text := current_setting('mos.bootstrap_role');
  pw text := current_setting('mos.bootstrap_password');
  member_of text := current_setting('mos.bootstrap_member_of');
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
    EXECUTE format('ALTER ROLE %I LOGIN PASSWORD %L', r, pw);
  ELSE
    EXECUTE format('CREATE ROLE %I LOGIN PASSWORD %L', r, pw);
  END IF;
  EXECUTE format('GRANT %I TO %I', member_of, r);
END $$
"""


# Login roles db-bootstrap makes: group role, default user, password variable, local password.
BOOTSTRAP_ROLES = {
    "app": ("mos_app", "mos_app_user", "MOS_APP_DB_PASSWORD", "mos_app"),
    "relay": ("mos_relay", "mos_relay_user", "MOS_RELAY_DB_PASSWORD", "mos_relay"),
    "purge": ("mos_purge", "mos_purge_user", "MOS_PURGE_DB_PASSWORD", "mos_purge"),
    "platform": ("mos_platform", "mos_platform_user", "MOS_PLATFORM_DB_PASSWORD", "mos_platform"),
    "auditor": ("mos_auditor", "mos_auditor_user", "MOS_AUDITOR_DB_PASSWORD", "mos_auditor"),
}


async def _bootstrap(
    app_user: str, password: str, owner_url: str | None = None, *, member_of: str = "mos_app"
) -> None:
    """Create or update a login role in ``member_of``. Postgres quotes the names and password
    itself (format %I/%L), passed in as bound transaction-local settings, so nothing is
    spliced."""
    if not app_user.replace("_", "").isalnum():
        raise SystemExit("invalid role name")
    if member_of not in {group for group, *_ in BOOTSTRAP_ROLES.values()}:
        raise SystemExit("invalid group role")
    engine = create_async_engine(owner_url or str(get_settings().migration_database_url))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "SELECT set_config('mos.bootstrap_role', :role, true), "
                "set_config('mos.bootstrap_password', :pw, true), "
                "set_config('mos.bootstrap_member_of', :member_of, true)"
            ),
            {"role": app_user, "pw": password, "member_of": member_of},
        )
        await conn.execute(text(_BOOTSTRAP_ROLE))
    await engine.dispose()


def _kpi_lock() -> None:
    """Adds new KPI versions to the lock. A published version is never re-locked: change
    it by adding a new version file instead."""
    from mos.measurement.registry import LOCK_FILE, load, lock_entries

    current = lock_entries(load())
    locked: dict[str, str] = json.loads(LOCK_FILE.read_text()) if LOCK_FILE.exists() else {}
    changed = sorted(k for k in locked.keys() & current.keys() if locked[k] != current[k])
    removed = sorted(locked.keys() - current.keys())
    if changed or removed:
        raise SystemExit(
            f"published KPI versions cannot change or disappear: {changed + removed}; "
            "add a new version file instead"
        )
    added = sorted(current.keys() - locked.keys())
    LOCK_FILE.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    sys.stdout.write(f"locked {len(added)} new version(s): {', '.join(added) or '-'}\n")


async def _global_pause(active: bool, reason: str, actor: str) -> str:
    """Operator-level pause of every organization (SECURITY_AND_GOVERNANCE.md §4). Runs with
    the migration (owner) role: the app role can only read ``platform_pause``."""
    engine = create_async_engine(str(get_settings().migration_database_url))
    try:
        async with engine.begin() as conn:
            if active:
                await conn.execute(
                    text(
                        "INSERT INTO platform_pause (id, reason, actor) "
                        "SELECT gen_random_uuid(), :reason, :actor "
                        "WHERE NOT EXISTS "
                        "(SELECT 1 FROM platform_pause WHERE released_at IS NULL)"
                    ),
                    {"reason": reason, "actor": actor},
                )
                return "global pause is active"
            await conn.execute(
                text(
                    "UPDATE platform_pause SET released_at = now(), released_by = :actor, "
                    "release_reason = :reason WHERE released_at IS NULL"
                ),
                {"reason": reason, "actor": actor},
            )
            return "global pause released"
    finally:
        await engine.dispose()


async def _plans_sync(actor: str) -> str:
    """Add the price list's plans to the plan catalogue, as the platform role."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from mos.plans import price_list  # imported here so other commands skip it

    engine = create_async_engine(str(get_settings().platform_database_url))
    try:
        async with AsyncSession(engine) as session, session.begin():
            done = await price_list.sync(session, admin=actor)
    finally:
        await engine.dispose()
    return f"added {', '.join(done.added) or '-'}; already there {', '.join(done.present) or '-'}"


def _agents_lock() -> None:
    """Adds new agent definition versions to the lock; published versions never change."""
    from mos.agents.registry import LOCK_FILE, load, lock_entries, lock_problems

    registry = load()
    locked: dict[str, str] = json.loads(LOCK_FILE.read_text()) if LOCK_FILE.exists() else {}
    problems = lock_problems(registry, locked)
    if problems:
        raise SystemExit(
            f"published agent versions cannot change or disappear: {problems}; "
            "add a new version file instead"
        )
    current = lock_entries(registry)
    added = sorted(current.keys() - locked.keys())
    LOCK_FILE.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    sys.stdout.write(f"locked {len(added)} new version(s): {', '.join(added) or '-'}\n")


async def _agents_eval(
    agent_id: str, version: int | None, org_id: str, brand_id: str, write: bool
) -> str:
    """Runs an agent version's eval set, and its previous version's as the baseline, with
    this environment's model gateway. Costs are recorded under ``org_id``."""
    from uuid import UUID

    import mos.registry  # noqa: F401  (every model's table, for the agent_execution foreign keys)
    from mos.agent_context.tools import catalogue
    from mos.agents import evaluation
    from mos.agents.registry import registry
    from mos.core.db import OrgContext, get_sessionmaker, tenant_session
    from mos.knowledge.embeddings import LocalHashingEmbedder
    from mos.model_gateway.service import build_gateway

    reg = registry()
    definition = reg.get(agent_id, version)
    if definition is None:
        raise SystemExit(f"unknown agent version {agent_id}@{version or 'active'}")
    settings = get_settings()
    maker = get_sessionmaker()
    gateway = build_gateway(settings, ledger=maker)
    eval_set = evaluation.eval_sets()[definition.id]
    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    previous = evaluation.previous_version(reg, definition)
    # Only the tools' argument models are used: in evals, tools answer from the case stubs.
    tools = catalogue(LocalHashingEmbedder())
    reports = []
    for target in [definition, previous] if previous else [definition]:
        async with tenant_session(ctx, maker) as session:
            reports.append(
                await evaluation.run(
                    session, ctx, gateway, target, eval_set, brand_id=UUID(brand_id), tools=tools
                )
            )
    route = gateway.primary_route(definition.model_policy.task_type)
    record = evaluation.record_for(
        definition,
        reports[0],
        reports[1] if previous else None,
        route=route,
        run_on=datetime.now(UTC).date(),
    )
    if write:
        path = evaluation.RESULTS_FILE
        stored = json.loads(path.read_text()) if path.exists() else {}
        stored[definition.ref] = record.model_dump(mode="json")
        path.write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n")
    failed = {
        report.agent: [
            f"{r.case_id}: {'; '.join(r.failures)}" for r in report.results if not r.passed
        ]
        for report in reports
    }
    return json.dumps({"record": record.model_dump(mode="json"), "failed": failed}, indent=2)


async def _audit_verify(url: str) -> tuple[bool, str]:
    """Every organization's audit chain, as the read-only auditor role (backlog 1.2.6)."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from mos.audit import service as audit

    engine = create_async_engine(url)
    try:
        async with AsyncSession(engine) as session, session.begin():
            chains = await audit.verify_all(session)
    finally:
        await engine.dispose()
    broken = [
        {"org_id": str(c.org_id), "first_broken_seq": c.report.first_broken_seq}
        for c in chains
        if not c.report.ok
    ]
    report = {
        "organizations": len(chains),
        "events": sum(c.report.events_checked for c in chains),
        "broken": broken,
    }
    return not broken, json.dumps(report, indent=2)


async def _restore_drill(
    owner_url: str,
    auditor_url: str,
    before: dict[str, Any] | None,
    restore_started_at: datetime | None,
) -> tuple[bool, dict[str, Any]]:
    """Backup and restore drill (backlog 9.5.2): with no snapshot, take one of the database;
    with one, verify the database (a restored copy) against it. Reads only."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from mos.audit import restore_drill as drill

    owner_engine, auditor_engine = create_async_engine(owner_url), create_async_engine(auditor_url)
    try:
        async with (
            AsyncSession(owner_engine) as owner,
            owner.begin(),
            AsyncSession(auditor_engine) as auditor,
            auditor.begin(),
        ):
            if before is None:
                return True, (await drill.snapshot(owner, auditor, datetime.now(UTC))).as_json()
            result = await drill.verify(
                owner,
                auditor,
                drill.Snapshot.from_json(before),
                restore_started_at=restore_started_at,
            )
            return result.ok, result.as_json()
    finally:
        await owner_engine.dispose()
        await auditor_engine.dispose()


async def _schedules_bootstrap(settings: Settings) -> str:
    from mos.orchestration import client as temporal
    from mos.orchestration.schedules import ensure_schedules

    ids = await ensure_schedules(await temporal.connect(settings), settings)
    return "schedules up to date: " + ", ".join(ids)


async def _observation_partitions(months_back: int, months_ahead: int) -> str:
    from mos.measurement.partitions import ensure

    engine = create_async_engine(str(get_settings().migration_database_url))
    try:
        async with engine.begin() as conn:
            report = await ensure(
                conn,
                datetime.now(UTC).date(),
                months_back=months_back,
                months_ahead=months_ahead,
            )
    finally:
        await engine.dispose()
    return json.dumps(
        {
            "made": report.made,
            "first": report.first.isoformat(),
            "last": report.last.isoformat(),
            "rows_in_default": report.in_default,
        }
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mos")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="alembic upgrade head")
    sub.add_parser("storage-bootstrap", help="create the local MinIO bucket (local/CI)")
    sub.add_parser("openapi", help="print the OpenAPI document (source of the web API client)")
    sub.add_parser("kpi-lock", help="record new KPI versions in the registry lock file")
    sub.add_parser("agents-lock", help="record new agent definition versions in the lock file")
    evals = sub.add_parser("agents-eval", help="run an agent version's evals against a model")
    evals.add_argument("agent")
    evals.add_argument("--version", type=int)
    evals.add_argument("--org", required=True, help="organization the eval costs go to")
    evals.add_argument("--brand", required=True)
    evals.add_argument("--write", action="store_true", help="record the result for promotion")
    work = sub.add_parser("worker", help="run a Temporal worker for one pool")
    work.add_argument("--pool", required=True, choices=["orchestration", "connectors", "agents"])
    boot = sub.add_parser("db-bootstrap", help="create or update a login role")
    boot.add_argument("--role", choices=sorted(BOOTSTRAP_ROLES), default="app")
    boot.add_argument("--app-user", help="login name (default per role)")
    boot.add_argument("--password-env", help="variable holding the password (default per role)")
    sub.add_parser("outbox-relay", help="deliver outbox events to streams and workflows")
    sub.add_parser("audit-verify", help="check every organization's audit chain (exit 1 if broken)")
    sub.add_parser("schedules-bootstrap", help="create or update the Temporal schedules")
    parts = sub.add_parser(
        "observation-partitions", help="make the monthly metric_observation partitions"
    )
    from mos.measurement.partitions import MONTHS_AHEAD, MONTHS_BACK

    parts.add_argument("--months-back", type=int, default=MONTHS_BACK)
    parts.add_argument("--months-ahead", type=int, default=MONTHS_AHEAD)
    snap = sub.add_parser(
        "restore-snapshot", help="record what a restore drill must find (9.5.2; read only)"
    )
    snap.add_argument("--out", required=True, help="file to write the snapshot to")
    check = sub.add_parser(
        "restore-verify", help="check a restored copy against a snapshot (exit 1 if not)"
    )
    check.add_argument("--snapshot", required=True)
    check.add_argument("--restore-started-at", help="ISO time the restore began, for the RTO")
    new_connector = sub.add_parser(
        "connector-new", help="copy the connector template for a new platform (dev only)"
    )
    new_connector.add_argument("platform", help="platform key, e.g. acme_ads")
    for name, help_text in (
        ("pause-global", "pause every organization's actions (operator emergency stop)"),
        ("resume-global", "release the global pause"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--reason", required=True)
        cmd.add_argument("--actor", required=True, help="who is doing this (for the record)")
    plans_sync = sub.add_parser("plans-sync", help="add the price list's plans to the catalogue")
    plans_sync.add_argument("--actor", required=True, help="who is doing this (for the record)")
    return parser


def main() -> None:
    # Workers, the relay and one-off commands: no request URL (or token in one) in the logs.
    quiet_http_clients()
    args = build_parser().parse_args()

    if args.command == "plans-sync":
        sys.stdout.write(asyncio.run(_plans_sync(args.actor)) + "\n")

    if args.command == "migrate":
        sys.exit(subprocess.call(["alembic", "upgrade", "head"]))  # noqa: S607
    if args.command == "db-bootstrap":
        group, default_user, default_env, local_password = BOOTSTRAP_ROLES[args.role]
        password_env = args.password_env or default_env
        password = os.environ.get(password_env)
        # Hosted: the password comes from the secret store and must be a real one.
        hosted = get_settings().environment not in ("local", "ci")
        if hosted and (not password or len(password) < 24):
            raise SystemExit(f"{password_env} must hold a password of 24+ characters")
        asyncio.run(
            _bootstrap(args.app_user or default_user, password or local_password, member_of=group)
        )
    if args.command == "openapi":
        from mos.main import create_app  # imported here so other commands skip building the app

        document = create_app(Settings(environment="ci")).openapi()
        sys.stdout.write(json.dumps(document, indent=2, sort_keys=True) + "\n")
    if args.command in ("pause-global", "resume-global"):
        message = asyncio.run(
            _global_pause(args.command == "pause-global", args.reason, args.actor)
        )
        sys.stdout.write(message + "\n")
    if args.command == "kpi-lock":
        _kpi_lock()
    if args.command == "agents-lock":
        _agents_lock()
    if args.command == "agents-eval":
        sys.stdout.write(
            asyncio.run(_agents_eval(args.agent, args.version, args.org, args.brand, args.write))
            + "\n"
        )
    if args.command == "audit-verify":
        intact, report = asyncio.run(_audit_verify(str(get_settings().auditor_database_url)))
        sys.stdout.write(report + "\n")
        if not intact:
            sys.exit(1)
    if args.command == "observation-partitions":
        sys.stdout.write(
            asyncio.run(_observation_partitions(args.months_back, args.months_ahead)) + "\n"
        )
    if args.command == "schedules-bootstrap":
        sys.stdout.write(asyncio.run(_schedules_bootstrap(get_settings())) + "\n")
    if args.command == "outbox-relay":
        from mos.orchestration import relay  # imported here so other commands skip Temporal

        asyncio.run(relay.run(get_settings()))
    if args.command == "worker":
        from mos.orchestration import worker  # imported here so other commands skip Temporal

        asyncio.run(worker.run(get_settings(), args.pool))
    if args.command in ("restore-snapshot", "restore-verify"):
        settings = get_settings()
        verifying = args.command == "restore-verify"
        before = json.loads(Path(args.snapshot).read_text()) if verifying else None
        started = (
            datetime.fromisoformat(args.restore_started_at)
            if verifying and args.restore_started_at
            else None
        )
        ok, out = asyncio.run(
            _restore_drill(
                str(settings.migration_database_url),
                str(settings.auditor_database_url),
                before,
                started,
            )
        )
        if verifying:
            sys.stdout.write(json.dumps(out, indent=2) + "\n")
        else:
            Path(args.out).write_text(json.dumps(out, indent=2) + "\n")
            sys.stdout.write(f"snapshot of {len(out['rows'])} organizations: {args.out}\n")
        if not ok:
            sys.exit(1)
    if args.command == "connector-new":
        from mos.connectors.scaffold import scaffold

        try:
            made = scaffold(args.platform, Path.cwd())
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        sys.stdout.write(f"wrote {made.package} and {made.test}; see docs/CONNECTOR_SDK.md\n")
    if args.command == "storage-bootstrap":
        settings = get_settings()
        if settings.environment not in ("local", "ci"):
            raise SystemExit("storage-bootstrap is for local/ci; buckets come from IaC")
        S3ObjectStore.from_settings(settings).ensure_bucket()


if __name__ == "__main__":
    main()
