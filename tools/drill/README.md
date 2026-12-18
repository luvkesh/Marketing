# Restore drill, locally (backlog 9.5.2)

The staging drill restores RDS to a point in time (docs/DEPLOYMENT_ARCHITECTURE.md §6).
Locally, a `pg_dump`/`pg_restore` copy stands in for the restored instance, so the checks
can be run end to end against the database from `make up` and `make migrate`:

```
cd apps/api
export PGPASSWORD=mos
O=postgresql+asyncpg://mos:mos@localhost:5432
A=postgresql+asyncpg://mos_auditor_user:mos_auditor@localhost:5432
MOS_MIGRATION_DATABASE_URL=$O/mos MOS_AUDITOR_DATABASE_URL=$A/mos \
  uv run python -m mos.cli restore-snapshot --out /tmp/snap.json
START=$(date -u +%Y-%m-%dT%H:%M:%S+00:00)
psql -h localhost -U mos -d postgres -c "DROP DATABASE IF EXISTS mos_drill" -c "CREATE DATABASE mos_drill"
pg_dump -h localhost -U mos -Fc mos | pg_restore -h localhost -U mos -d mos_drill --no-owner
MOS_MIGRATION_DATABASE_URL=$O/mos_drill MOS_AUDITOR_DATABASE_URL=$A/mos_drill \
  uv run python -m mos.cli restore-verify --snapshot /tmp/snap.json --restore-started-at $START
```

`restore-verify` prints the measured data loss window (RPO) and restore time (RTO) and exits
1 when a check fails. Run on 2026-12-17 against a test database of 6 organizations: ok,
RPO 0 s, RTO 3 s.
